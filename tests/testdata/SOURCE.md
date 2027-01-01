# Where these files come from

- `annotations/`, 2026-12-25 (#3180): the check-run annotations GitHub
  keeps of three cancelled jobs, each the whole answer of `gh api
  repos/<repository>/check-runs/<job's id>/annotations`, unedited
  beyond the whitespace biome formats JSON to (each document decodes
  identically).
  - `out-of-time.json`: monumental-archive/.github job 113563415042,
    the signing-log watch stopped at its 30-minute limit.
  - `by-hand.json`: monumental-archive/iiif-server job 159824017371, in
    a run a person cancelled.
  - `superseded.json`: monumental-archive/.github job 159812757381, in
    a run a newer one replaced.
- `biome-2.6.11/`, 2026-12-29 (#3665): the report biome 2.6.11 writes to
  `--reporter-file` under `--reporter=json`, on macOS arm64, as
  `tests/unit/test_biome.py` reads it, unedited beyond the whitespace
  biome formats JSON to and each diagnostic's list of advice, empty in
  all of them and left out: its key is one the spelling lint refuses.
  `bad.ts` holds the byte ff, `a.ts` one clean
  export, and `package-lock.json` an empty object.
  - `unread.json`: `biome ci bad.ts`, which ended 1.
  - `unread-beside.json`: `biome ci a.ts bad.ts`, which ended 0.
  - `check-unread-beside.json`: `biome check --write a.ts bad.ts`,
    which ended 0.
  - `unread-and-findings.json`: `biome ci a.ts bad.ts lint.ts`, which
    ended 1; `lint.ts` holds a `debugger` and a `==`, and is not in
    biome's form.
  - `none.json`, `check-none.json`: `biome ci package-lock.json` and
    `biome check --write package-lock.json`; each ended 1.
- `cargo-1.100.1-edges/` and `cargo-1.100.1-weak-feature/`, 2027-01-01
  (#4000): what cargo 1.100.1 prints for two scratch workspaces, on macOS
  arm64, as `tests/unit/test_msrv_plan.py` reads it, unedited beyond the
  scratch directory's path, written `/scratch`, and the whitespace biome
  formats JSON to. A `<member>.txt` is `cargo tree --locked -e
  normal,build --target all --prefix none --format {p} -p <member>@0.1.0
  --manifest-path Cargo.toml <features>`, and `metadata.json` is `cargo
  metadata --format-version 1 --locked --manifest-path Cargo.toml
  <features>`.
  Each crate outside a workspace's members is in its `exclude`.
  - `cargo-1.100.1-edges/`, under `--all-features`: twelve members, and ten
    crates they depend on. `app` has a
    dependency of every kind, and each other member one kind: `tool` a dev
    one, `transits` one that has a dependency, `renames` a renamed one,
    `opts` an optional one, `lacks` one that declares no `rust-version`,
    `windows` one under `cfg(windows)`, `builds` a build one, `both` one
    that is normal and dev, `reaches` the member `tool`, `holds` the crate
    `via`, and `relays` the member `holds`.
  - `cargo-1.100.1-weak-feature/`: the members `app` and `other`, which
    does not publish, and the crate `dep`, at `rust-version = "1.99"`.
    `app` depends on `other`, and optionally on `dep`; its feature `f` is
    `dep?/x` and its feature `use` is `dep:dep`. `f/` is under
    `--features f` and `use/` under `--features use`.
- `cargo-deny-0.22.3-std-replacements/`, 2026-12-26 (#3279): what
  `cargo-deny deny --manifest-path Cargo.toml --config <file> --format
  json check bans` writes to stderr, cargo-deny 0.22.3, the config
  holding `[bans.std-replacements]` alone, for a scratch package, as
  `tests/unit/test_std_replacements.py` reads it, unedited beyond the
  scratch directory's path, written `/scratch`. Stdout is empty in each.
  - `replaced.jsonl`: the package depends on `lazy_static` and
    `once_cell`, both on the upstream list; exit 2.
  - `unreachable.jsonl`: the same package, with an empty `TMPDIR` and
    `https_proxy` naming a port nothing listens on, so the list could
    not be cloned; exit 0.
  - `clean.jsonl`: a package that depends on `bitflags` at 1 and at 2,
    neither on the list, run with `--log-level info`: `INFO` log lines
    and a duplicate-version diagnostic of severity `warning`; exit 0.
- `std-replacement-data/all.bin`, 2026-12-30 (#3861): the list of crates
  the standard library replaces, as cargo-deny 0.22.3 clones it: the file
  of that name on the branch `collated` of EmbarkStudios/
  std-replacement-data, at 680f11e098e077b2107e066085baecde0e700c72,
  unedited. `tests/repo/test_deny_lint.py` serves it from a repository of
  its own.
- `clippy-1.100.1-lint-names/`, 2026-12-25 (#3236): what `cargo clippy
  -q --all-targets --keep-going` prints, both streams, at Rust 1.100.1
  for a scratch crate that writes a lint name clippy does not hold in
  every place one can stand, as `tests/unit/test_rust_lint.py` reads it,
  unedited. The crate's `[lints.clippy]` holds `no_such_lint`,
  `blacklisted_name` and `pub_enum_variant_names`, its `src/lib.rs`
  sets `cyclomatic_complexity` and `should_assert_eq` by attribute, and
  the command line ends `-D warnings -D clippy::all -A unknown_lints`,
  then `-A` of `not_yet_a_lint`, `integer_arithmetic` and
  `unsafe_vector_initialization`, each spelled `clippy::<name>`.
  - `plain.txt`: into a file.
  - `colour.txt`: the same under `CARGO_TERM_COLOR=always`.
- `go-1.27.5-gobco-1.3.4-cgo.json`, 2026-12-28 (#3625): what `go version
  -m -json` prints for gobco 1.3.4 built with `CGO_ENABLED=1`, go 1.27.5,
  mise 2026.12.20's `go:` backend, in run 52403063767 of this repository
  on ubuntu-26.04, as `tests/unit/test_go_toolchain.py` reads it, unedited
  beyond the whitespace biome formats JSON to. The four `CGO_*FLAGS`
  settings are empty, and Go wrote no `Value` for them.
- `mise-2026.12.16-npm-rimraf-3.0.2/`, 2026-12-26 (#3280): what `mise
  lock --upgrade` writes, mise 2026.12.16, over an empty `mise.lock` and
  a `mise.toml` that pins `"npm:rimraf" = "3.0.2"` alone, with an empty
  global config, unedited. `tests/support/mise_npm.py` plants each under
  its own name; here they end `.txt`, so that the canon's linters do not
  read them as its own lockfile and package.json.
  - `lock.txt`: `mise.lock`.
  - `aube-lock.txt`, `package.txt`: `aube-lock.yaml` and `package.json`
    in `.mise/locks/npm-rimraf/3.0.2/`. The deprecation notices are the
    npm registry's records of each package.
- `mise-2026.12.20-gitsign-0.18.1-lock.txt`, 2026-12-28 (#3548): this
  repository's `mise.release.lock` at `ca13bfde`, unedited: Renovate's
  bump of gitsign to 0.18.1, a tag with no release, so each of its
  platform tables holds a provenance and no download. `mise lock`
  2026.12.20 writes the same entry. It ends `.txt` as the lock above does.
- `mise-2026.12.22-pipx-yamllint-1.38.0/`, 2026-12-30 (#3618): what `mise
  lock --upgrade` writes, mise 2026.12.22 and uv 0.14.0, over an empty
  `mise.lock` and a `mise.toml` that pins `"pipx:yamllint" = "1.38.0"`
  alone, with an empty global config, unedited.
  `tests/unit/test_toolbelt_lock.py` plants each under its own name; here
  they end `.txt`, so that the canon's linters do not read them as TOML of
  its own.
  - `lock.txt`: `mise.lock`.
  - `uv-lock.txt`, `pyproject.txt`: `uv.lock` and `pyproject.toml` in
    `.mise/locks/pipx-yamllint/1.38.0/`.
- `shard-times/`, 2026-12-08 (#2664): each runner's own report of
  each unit's time, as `tests/unit/test_shard_times.py` reads it, captured
  on macOS arm64 and unedited beyond the whitespace biome formats JSON
  to and the final newline pytest's report lacks (each document decodes
  identically).
  - `mise-2026.12.2-lints.json`: `mise run --report-file <file>
    lint:toml ::: lint:task-shell ::: lint:go` in this repository,
    mise 2026.12.2; three tasks `passed`.
  - `mise-2026.12.2-skipped.json`: the same flag over a scratch
    `mise.toml` whose `lint:fresh` has `sources = ["in.txt"]` and
    `outputs = ["out.txt"]`, run once, `out.txt` touched, then run
    again with `lint:plain` (`run = "true"`): `lint:fresh` is
    `skipped`, with a `duration_ms` of 1.
  - `pytest-9.2.0-xunit1.xml`: `belt measured pytest
    tests/test_findings.py tests/test_arguments.py --junitxml <file>
    -o junit_family=xunit1` in this repository, pytest 9.2.0; 81
    testcases.
  - `nextest-0.9.152-junit.xml`: cargo-nextest 0.9.152 over a scratch
    workspace of two crates, `alpha` (tests `tests::t_one`,
    `tests::t_two`) and `beta` (`tests::t_one`, and the integration
    test `tests/it.rs`, `t_three` and `t_four`), run `cargo nextest run
    --workspace --tool-config-file org:<config> --profile org` with a
    config of `[profile.org.junit]` `path = <file>`; rust 1.97.1.
  - `vitest-5.1.2-durations.json`: the durations reporter the belt
    carried until #2732, which wrote the `{file: milliseconds}` that
    `belt/shard_runner.py`'s protocol keeps, in a scratch project of
    four test files (`t/a`, `t/b`, `t/merge`, `t/x/t/merge`, each
    `.test.js`, each one test that waits 20 ms), vitest 5.1.2 on node
    26.14.0, run `vitest run --shard=1/2` with ORG_SHARD_SHARE naming
    `t/merge.test.js` and `t/b.test.js` and ORG_SHARD_DURATIONS this
    file.
  - `go-1.27.4-test.txt` and `go-1.27.4-reader.json`: `go test ./...`
    over a scratch module `ex` of two packages, `ex/a` (an empty test,
    cached from an earlier run) and `ex/b` (a test that sleeps 202 ms,
    changed since), go 1.27.4, its output piped through `belt
    shard-times go <file>`: the output as the reader copied it, and
    what it wrote.
- `nextest-shards/`, 2026-12-27 (#3390): the report `belt
  coverage-measure test rust-export` kept for each of three shards of
  `belt measured cargo nextest run`, on Rust 1.100.1, cargo-nextest
  0.9.154, cargo-llvm-cov 0.9.4 and macOS arm64, as
  `tests/unit/test_coverage_merge.py` reads them. The crate has two
  tests, so the third shard was dealt none: it ran `true`, and its
  report is of the profiles its listing left. Unedited beyond the
  crate's directory, written `/probe`, and a newline at the end.
- `gomu/`, 2026-12-25 (#3237): JSON reports of gomu at commit
  `2b8cab1f8f6ecea9cc5a4238be091383560dfd47`, the belt's pin, unedited
  beyond the whitespace biome formats JSON to, the project's own directory,
  written `/probe`, and go's, written `/goroot`, as
  `tests/unit/test_mutants_go.py` reads them. gomu was built with and run
  under go 1.27.5 on macOS arm64. The project: a module `example.com/p` of
  one package, `a/a.go`, the test file's `SOURCE`, its records of mutants
  included; and six tests, `Greater` both ways, `Count` of 4, 5, 9 and 0,
  `Often` both ways, `Write` of one word, one call of `Calls`, and `Pick`
  of 2 to 5. At the module's root, `--workers 4` on each run:
  - `whole.json`: `gomu run --incremental=false --fresh --shard 1/1
    --output json --fail-on-gate=false`. 63 mutants: 33 killed, 4 timed
    out, 8 survived, 15 not covered, 3 not viable;
  - `part-1.json`, `part-2.json`, `part-3.json`: the same with `--shard
    1/3` to `3/3` and `--verify 20`, which disagreed on none. `gomu merge
    --output json --fail-on-gate=false <the three>` gave a report of the
    mutants, statuses and offsets of `whole.json`, and of the first two
    alone exit 2 and the words the rows on a missing part plant;
  - `change.json`: a second commit rewrites `Pick` alone, as
    `CHANGED_SOURCE` has it, and its test, which reads `Pick(5)[1]`. Then
    `gomu run --changed-lines --base-sha <the first commit> --fresh --shard
    1/1 --output json --fail-on-gate=false`. 20 mutants, all in `Pick`: 7
    killed, 4 timed out, 3 survived, 2 not covered, 1 not viable, and 3
    ERROR, whose array is too short for the test.
- `stryker-10.1.1-report.json`, 2026-12-07 (#2638, section E):
  StrykerJS 10.1.1's JSON report, unedited beyond the whitespace biome
  formats JSON to (the document decodes identically). The project:
  `package.json` with devDependencies `@stryker-mutator/core` 10.1.1,
  `@stryker-mutator/vitest-runner` 10.1.1 and `vitest` ^3 (3.2.7
  resolved); `stryker.config.json`
  `{"testRunner":"vitest","plugins":["@stryker-mutator/vitest-runner"],"mutate":["src/add.js"]}`;
  `src/add.js`, `add(a, b)` returning `a - b` when `a > 100`, else
  `a + b`; `src/add.test.js`, the tests "adds two small numbers"
  (`add(1, 2)` is 3) and "is defined". Run:
  `node_modules/.bin/stryker run stryker.config.json --mutate src/add.js
  --reporters json,progress-append-only`, on node 24.12.0. 8 mutants:
  4 killed, 2 survived (`coveredBy: ["0"]`), 2 with no coverage.
- `stryker-10.1.1-probe/`, 2026-12-24 (#2996): what StrykerJS 10.1.1
  and vitest 5.1.2 made of one scratch project, on node 24.12.0 and
  macOS arm64, unedited beyond the whitespace biome formats JSON to and
  the project's own directory, written `/probe`.
  The project: `pnpm add -D @stryker-mutator/core@10.1.1
  @stryker-mutator/vitest-runner@10.1.1 vitest@5.1.2`;
  `stryker.config.json`
  `{"testRunner":"vitest","plugins":["@stryker-mutator/vitest-runner"],"mutate":["src/**/*.ts"]}`;
  a `vitest.config.ts` of two projects, `unit` (`unit/**/*.test.ts`) and
  `slow` (`slow/**/*.test.ts`); five sources, `src/grade.ts` (three
  `if`s), `src/site.ts` (a `// Stryker disable next-line
  ArithmeticOperator: probe reason`), `src/size.ts` (one `if`),
  `src/lone.ts` (no test imports it) and `src/types.ts` (an interface);
  and four test files, whose text the reports hold, but for
  `unit/none.test.ts`, which imports no source. 36 mutants: 21 killed,
  8 survived, 6 not covered, 1 ignored.
  - `exchange.json`: the bytes `stryker serve stdio` read (`sent`) and
    wrote (`received`), each as one JSON string, since a message's
    header ends in CRLF: `configure`, then `discover` for
    `src/grade.ts` lines 5 to 7, `src/site.ts` and `src/types.ts`. Sent
    again on 2026-12-30 with `./` before each path (#3724), from the
    sources the reports hold and an interface; the answer was the same
    to the byte.
    `refused` is what it wrote where `configFilePath` was `none.json`.
  - `vitest-list.json`: `vitest list --filesOnly --json`.
  - `typescript-<k>-of-4.json`: what `belt mutants-typescript gate` kept
    for MUTANTS_SHARD `1/4` to `4/4`, every source line added since an
    empty base: StrykerJS's listing, and its report of a run under one
    test file, null for the fourth, whose test imports nothing mutated.
  - `whole-report.json`: the report of one run over the five files and
    every test, `stryker run stryker.config.json --inPlace --mutate
    <the five files> --concurrency 2 --reporters
    json,progress-append-only`.
- `stryker-10.1.1-population/exchange.json`, 2026-12-30 (#3724): what
  `stryker serve stdio` 10.1.1 answered `discover` about one scratch
  project's `mutate` list, on node 24.12.0 and macOS arm64, unedited but
  for the project's own directory, written `/probe` in `log`. The
  project: `npm install --save-exact @stryker-mutator/core@10.1.1
  @stryker-mutator/vitest-runner@10.1.1 vitest@5.1.2`;
  `stryker.config.json`
  `{"testRunner":"vitest","plugins":["@stryker-mutator/vitest-runner"],"mutate":["src/**/*.{ts,tsx}","!src/**/*.test.ts"]}`;
  one function of an `if` in each of `src/one.ts`, `src/sub/two.tsx`,
  `src/01.ts`, `src/1.ts`, `src/{01..03}.ts`, `src/one.test.ts` and
  `src/.hid/three.ts`; and `src/types.ts`, an interface under a
  `// Stryker disable next-line all`. Each exchange has the `mutate`
  list it ran under, the files named (`among`, null for none), the bytes
  the server wrote (`received`) and what it logged (`log`), a line for
  each file from the belt's plugin, `comments`. `whole` names no file;
  `named` names two; `range` and `nothing` run under another list.
  The rest are of a second project, the same but for its
  list, `*.ts` and `src/**/*.ts`, and its files, each
  `export const n = 1 + 2;`: `src/a*b.ts`, `src/a?b.ts`, `src/[id].ts`,
  `src/(group).ts`, `src/{1..3}.ts`, `src/a!b.ts`, `src/one.ts`, `!a.ts`
  and `#a.ts`, and beside them `a.ts`, `src/axb.ts`, `axxb`, `i`,
  `group`, `1` and `ab`, most of which the same names match as globs: a
  listing asked for each of the first nine, under its own name, spelled by
  `stryker_discover.literal`, and `entries`, whose `mutate` list is a
  range of each.
- `stryker-10.2.0-probe/`, 2026-12-24 (#3121): what StrykerJS 10.2.0
  made of two scratch projects, on node 24.12.0 and macOS arm64,
  unedited beyond the whitespace biome formats JSON to and three paths:
  the project's own directory, written `/probe`, the belt's, `/canon`,
  and the leg's temporary one, `/scratch`. Each project: `pnpm add -D
  @stryker-mutator/core@10.2.0 @stryker-mutator/vitest-runner@10.2.0
  vitest@5.1.2`; `stryker.config.json`
  `{"testRunner":"vitest","plugins":["@stryker-mutator/vitest-runner"],"mutate":["src/**/*.ts"]}`;
  one source, one test file.
  - `table-listing.json`: the `files` that `stryker serve stdio`
    answered `discover` with for `src/table.ts`, one object of three
    rows, each `{ label: "Letter", code: "ltr" }`. 10 mutants, all
    static.
  - `check-listing.json`: the same for `src/check.ts`, a constant and a
    function of an `if` that throws, `console.info` calls, one of them
    under `// Stryker disable next-line StringLiteral: a log's words`,
    and arrow functions; its text is in the reports. 33 mutants: 19
    killed, 12 survived, 2 excluded.
  - `check-whole.json`, `check-1-of-2.json`, `check-2-of-2.json`: the
    report StrykerJS left for `belt mutants-typescript` under
    MUTANTS_SHARD `1/1`, `1/2` and `2/2`, `belt/stryker_dealt.mjs`
    loaded.
- `stryker-10.2.0-comments.json`, 2026-12-25 (#3154): what `stryker
  serve stdio` 10.2.0 answered `belt mutants-typescript` about the
  disable comments of five files, on node 24.12.0 and macOS arm64,
  unedited beyond the whitespace biome formats JSON to and the project's
  own directory, written `/probe`. The project is
  `stryker-10.2.0-probe/`'s, its `mutate` list `src/**/*.ts`; no test
  ran. `sources` is each file's text; `log` what the server logged of
  the first, a line for each file from the belt's plugin
  (`belt/stryker_dealt.mjs`); and `answers`, in the order asked, the
  comment each `discover` had blanked in each file, by its index, and
  the `files` it answered.
- `security-config/`: what `audit:security-config` compares, as
  `tests/support/security_config.py` and
  `tests/unit/test_security_config.py` read it.
  - `repositories.json` and `listing.json`, 2026-11-15, and
    `defaults.json`, 2026-12-03, when the org recorded
    `dependabot_reachability` (#2222): the live org's answers, fetched
    with read-only `gh api` calls and reduced only by `jq`.
    `defaults.json` is
    `orgs/monumental-archive/code-security/configurations/defaults`
    (`jq .`); `repositories.json` is
    `.../configurations/265775/repositories`, each row's `status` and
    its repository's `name` and `private`; `listing.json` is
    `orgs/monumental-archive/repos`, paginated and slurped, each
    repository's `name` and `private`.
  - `org-default.json` and `org-private.json`, 2026-12-23 (#2803):
    copies of this repository's `security/` records at b8baed03, an
    input of the unit rows and not a second record.
- `security-insights/`, 2026-12-28 (#3341):
  `monumental-archive/edtf`'s `SECURITY-INSIGHTS.yml` as its default
  branch published it that day, last changed at e0e4a6da, its header
  comment moved below its `---` by `fix:yaml` (#3464) and nothing else
  edited. It declares schema v2.2.0 and fails it.
- `task-shell/shapes.txt`, 2026-12-28 (#3621): `probe/task.sh` at
  adcbde84, unedited, the task file run 52401400231 had shfmt 3.15.0
  parse, as `tests/unit/test_shell_tree.py` reads it: a `mise run` in
  each place shell runs one, and one in each it does not.
- `workflow-shell/`, 2026-12-24 (#3097): `monumental-archive/signer` at
  be622915, as `tests/unit/test_workflow_shell.py` reads it:
  `signer-sign.yml` is `.github/workflows/sign.yml`, whose 82-line step
  is the org's one block over the `run:` ceiling, its header comment
  moved below its `---` by `fix:yaml` (#3464) and nothing else edited,
  and `signer-debt.txt` is `security/workflow-shell-debt.txt`, unedited,
  which lists it.
