"""Every belt command's `--help`, word for word (#2706, #2803).

One row, `test_help`, one case per command line: a command, or a command
and its mode. What the help says is stated here and nowhere else in the
suite, and nothing in it is read back from the command's docstring or
parser, so a change to either is a change to this file. RULES holds the
commands that take no argument, whose help is one sentence; HELP holds
the whole text of the rest, as a terminal 80 columns wide shows it.

`belt --help` is the launcher's own: tests/unit/test_launcher.py.
"""

import sys

import pytest

from belt import launcher

# A command with no argument, and the sentence its help gives.
RULES = {
    "actions-fix": (
        "fix:actions: arbitre writes the fixes it has, and pins every `uses:`."
    ),
    "actions-allowed": "Compare the live org Actions allowlist with the belt's",
    "arbitre-findings": "Run arbitre online and record each result",
    "actions-lint": "Run arbitre on the tracked workflows, actions and templates",
    "attach-publish": "Attach and publish, or converge on a published release",
    "audit-adoption": (
        "Every org repository carries what its membership makes applicable."
    ),
    "audit-badges": "Re-check every README shield in the org against its issuer.",
    "audit-drafts": (
        "Every draft release org-wide explains itself, or the walk says which."
    ),
    "audit-scheduled": (
        "lint:audit-scheduled: every audit:* task has a workflow that runs it."
    ),
    "bash-portability": (
        "Check the tracked workflows, actions and shell files, then their EXIT traps"
    ),
    "bestpractices-drift": (
        "Compare a published Best Practices entry with the file it is answered from."
    ),
    "bestpractices-lint": (
        "Hold each `.bestpractices.json` to what the badge app reads (#379, #1288)."
    ),
    "biome-rules": (
        "Hold the org's biome config and domain table against biome's published schema"
    ),
    "biome-suppressions": "Check every path on stdin",
    "break-check": "Hold a pull request's title to what the change breaks",
    "caller-permissions": "Judge every caller's grant against its callee's requirement",
    "canon-bump": (
        "Move a tree's canon pins to the newest release, and lock what they name."
    ),
    "canon-pins": "Check every canon reference on the five surfaces",
    "capability-boundary": "Judge every tracked workflow",
    "check-go-stamps": "Run the step",
    "citation": "Render CITATION.cff from REUSE.toml",
    "citation-check": "Check the tree's citation against its sources",
    "citations": "Resolve docs/'s citations",
    "codecov-yml": "lint:codecov-yml: no repository tracks a Codecov config.",
    "cold-attested": "Check every tracked workflow and action",
    "coverage-branches": (
        "Hold the Rust branch-coverage floor in the deep tests (#1359)."
    ),
    "coverage-check": (
        "Hold the gate's coverage measurement to the committed floor (#652, #2706)."
    ),
    "coverage-exclusions": "Scan the tracked source and report",
    "coverage-go-branches": (
        "Measure Go condition coverage with gobco: the `go-branches` leg (#1546)."
    ),
    "deny-audit": "Judge each Rust workspace's advisories against the canon's VEX",
    "deny-lint": "Check each Rust workspace against the org's dependency policy",
    "derive-coverage-floor": (
        "Re-derive the coverage floor from the tree being released"
    ),
    "editorconfig": (
        "lint:editorconfig: whole-file hygiene against the tracked .editorconfig."
    ),
    "exclude-flags": "Set EXCLUDE_FLAGS, the members a Rust release leaves out",
    "exec-bits": "lint:exec-bits: every tracked file with a shebang is executable.",
    "from-digests": "Every FROM in a tracked Dockerfile is digest-pinned",
    "fuzz-corpus": (
        "lint:fuzz-build, and the committed corpus of a cargo-fuzz target (#1889)."
    ),
    "fuzz-search-go": "Run the scheduled Go fuzz search",
    "gate-cache-prune": (
        "Delete the cache entries a push to the default branch has replaced (#3908)."
    ),
    "gate-surface-lint": (
        "lint:gate-surface: every crate the publish path builds is compiled by the\n"
        "gate."
    ),
    "gitleaks": (
        "lint:gitleaks: a secret scan of the checked-out history, at commit depth."
    ),
    "go-fuzz-seeds": (
        "lint:go-fuzz-seeds: every Go fuzz target's seed corpus passes, race on."
    ),
    "go-vulns": "Judge each Go module's advisories against the canon's VEX",
    "hadolint": "lint:hadolint: every tracked Dockerfile, every severity a failure.",
    "input-forwarding": "Judge every local reusable-workflow call site's forwarding",
    "installer-pinned": "Judge every tracked workflow and action",
    "inventory-digests": "Inventory each pushed digest from the registry",
    "kept-examples": (
        "Name the run whose example database a Python search starts from (#3808)."
    ),
    "licence-texts": "Judge the tree's licence and its texts",
    "lock-arch": "Judge every tracked lock against the releases it names",
    "lock-follow": (
        "Write the locks a pull request's pins need, for its own head (#3461)."
    ),
    "lock-idempotent": (
        "The body of `audit:lock-idempotent`: each lock is what `mise lock` writes."
    ),
    "lock-platforms": "Report locked tools that lack a platform the release builds on.",
    "lychee-findings": "Run lychee and record each link it found broken",
    "machete": "lint:machete: no unused Rust dependency, read statically.",
    "markdown-fix": "fix:markdown: rumdl writes its fixes to the tracked markdown.",
    "markdown-lint": "lint:markdown: rumdl's full rule set over the tracked markdown.",
    "msrv-lint": "Hold every declared minimum to the toolchain it names",
    "mutants": "Run audit:mutants' legs; MUTANTS_LEG selects one",
    "nested-permissions": "Check every tracked workflow",
    "org-pins": "Check every org repository's canon references from the canon",
    "own-audits": "List this repository's own audit:* tasks",
    "notices-owed": (
        "lint:notices: what a release owes for its packages, asked before it (#3853)."
    ),
    "pack-wasm": "Run the pack step",
    "package-crates": "Run the Package step",
    "pg-clippy": "Run the task's body",
    "pg-upgrade-path": "Every published pgrx extension version reaches the current one",
    "pgrx-plan": "the matrix of Postgres versions the gate's pgrx job runs",
    "plan-producers": (
        "Join the policy's planned SBOM obligations to the legs that produce them."
    ),
    "policy-load": "Load the committed policy document against the pinned stele",
    "prepare-release": "Derive the release plan and write the tree it describes",
    "publish-crates": "Run against the job's environment and working directory",
    "pytest-run": "Run pytest on the belt's environment, measuring nothing",
    "python-fix": (
        "fix:python: ruff's safe fixes, then its format, over what lint:python reads."
    ),
    "python-lint": (
        "lint:python: ruff's lint and format check over the Python and ruff's configs."
    ),
    "python-types": "Type-check the tracked Python with mypy at its strictest",
    "queue-head": "Verify the merge group against its pull request's current head",
    "record-draft": (
        "Turn a leftover draft release into the written record of why it exists."
    ),
    "release-phases": "Judge each release orchestrator's commitment barrier",
    "release-preview": (
        "release:preview: what the next release would be, read-only, not in ci."
    ),
    "release-stub": (
        "lint:release-stub: a versioned repo carries its release stubs and changelog."
    ),
    "repro-issue": "Say what a failed audit found",
    "repro-latest": "Rebuild the latest release at its own tag, and end as that run",
    "repro-resolve": "Resolve the release and hand its facts to the next jobs",
    "reuse-lint": "lint:reuse: the tracked files comply with the REUSE specification.",
    "rust-build": "Build, stage and plan a Rust release binary",
    "scaffold-assembly": (
        "A repository built from scaffold/ survives the org's own gate"
    ),
    "security-config": (
        "Hold the org's security configuration records to what is live (#1213)."
    ),
    "security-release": "Decide whether to release to remedy an advisory",
    "semver-audit": "Judge each published crate's API against crates.io",
    "signer-pin": "Check the signer references in every tracked workflow",
    "signer-surface": (
        "Reconcile the signer's live allowlist with the declared surface (#349 S5)."
    ),
    "source-archive": "Run the step",
    "spec-drift": (
        "audit:spec-drift: the live SLSA source matrix still equals the pin (#349 S2)."
    ),
    "speed": ("Hold a repository's cases to the speed of its last release (#3296)."),
    "squash-message": "Compose the squash message and hold it to the commit canon",
    "std-replacements": "Find the crates of each workspace std replaces",
    "tag-release": "Tag the merged Release PR and cut its draft release",
    "task-names": ("Refuse a repository's task that takes a belt task's name (#3546)."),
    "task-shell": (
        "lint:task-shell: task shell lives in files of at most 15 lines (#1544)."
    ),
    "template-pins": "Check every template's canon pins",
    "testing-adoption": "Judge the tracked tree",
    "toml-fix": "fix:toml: taplo rewrites the tracked TOML to the org's format.",
    "toml-lint": (
        "lint:toml: taplo's format check and lint, at the org's format (#691)."
    ),
    "toolbelt-lock": "A locked install takes every pinned tool, on every platform",
    "trivy": (
        "lint:trivy: misconfiguration and committed-secret scan of the tracked files."
    ),
    "tsconfig-dials": "the org's TypeScript level",
    "types-lint": "the org's TypeScript type check",
    "typescript-properties-lint": (
        "The design conditions of a repository's fast-check properties (#1549)."
    ),
    "typos": "lint:typos: spell-check tracked files, contents and names, bar vendor/.",
    "unpack-go-legs": "Unpack the go-binary legs the release SBOM describes",
    "vendored": "Every tracked file under vendor/ matches its PINNED.toml",
    "version-mirrors": (
        "lint:version-mirrors: every version mirror carries the released version."
    ),
    "vex-one-per-merge": (
        "Refuse a pull request that changes more than one VEX decision (#1603)."
    ),
    "wasm-inventory-plan": "Emit the wasm-npm inventory plan",
    "workflow-shell": (
        "lint:workflow-shell: a `run:` block holds at most 15 lines (#1352)."
    ),
    "workspace-inherit": "Run the check once per workspace root, past a red one",
    "yaml-fix": (
        "fix:yaml: move each YAML file's header comment below its document start."
    ),
    "yaml-lint": (
        "lint:yaml: yamllint's full rule inventory over the hand-written YAML."
    ),
}
# Every other command line, and its whole help.
HELP = {
    "audit-legs": """\
usage: belt audit-legs [-h]
                       {repo-deep-tests,repo-dependencies,repo-mutants,repo-public-api,repo-records}

Decide which of a scheduled workflow's jobs apply to this tree (#1891).

positional arguments:
  {repo-deep-tests,repo-dependencies,repo-mutants,repo-public-api,repo-records}

options:
  -h, --help            show this help message and exit
""",
    "badges": """\
usage: belt badges [-h] {fix,lint}

Render or check the README badge block

positional arguments:
  {fix,lint}

options:
  -h, --help  show this help message and exit
""",
    "biome": """\
usage: belt biome [-h] {lint,types,fix}

biome against the org's generated config

positional arguments:
  {lint,types,fix}

options:
  -h, --help        show this help message and exit
""",
    "biome-domains": """\
usage: belt biome-domains [-h] DOMAINS NURSERY CONFIG

Hold the org's biome domain tables against the pinned biome

positional arguments:
  DOMAINS
  NURSERY
  CONFIG

options:
  -h, --help  show this help message and exit
""",
    "caller-pins": """\
usage: belt caller-pins [-h] {install,env} ...

Read a caller's build-input pins: the canon's one reader of them (#1333).

positional arguments:
  {install,env}

options:
  -h, --help     show this help message and exit
""",
    "caller-pins env": """\
usage: belt caller-pins env [-h] --input-of INPUT_OF pairs [pairs ...]

positional arguments:
  pairs

options:
  -h, --help           show this help message and exit
  --input-of INPUT_OF
""",
    "caller-pins install": """\
usage: belt caller-pins install [-h] --input-of INPUT_OF
                                [--if-pinned IF_PINNED] [--plain]
                                [tools ...]

positional arguments:
  tools

options:
  -h, --help            show this help message and exit
  --input-of INPUT_OF
  --if-pinned IF_PINNED
  --plain
""",
    "canon-files": """\
usage: belt canon-files [-h] {fix,lint}

Write the files the canon masters, or hold them to it

positional arguments:
  {fix,lint}

options:
  -h, --help  show this help message and exit
""",
    "canon-assert": """\
usage: belt canon-assert [-h] [--needs PATH] [--advice LINE]
                         TARGET [ARGUMENT ...]

Run one of the canon's stele audits over the org

positional arguments:
  TARGET
  ARGUMENT       after --: stele's own arguments

options:
  -h, --help     show this help message and exit
  --needs PATH   a tracked input the assertion reads; repeat for each
  --advice LINE  a line of the finding a red adds, naming the fix; repeat for
                 each
""",
    "canon-audit": """\
usage: belt canon-audit [-h]
                        {attestations,blast-radius,caller-permissions,release-tags,source-vsa}

Run one of the canon's stele audits by its name

positional arguments:
  {attestations,blast-radius,caller-permissions,release-tags,source-vsa}
                        the audit, as its task names it

options:
  -h, --help            show this help message and exit
""",
    "certificate-issues": """\
usage: belt certificate-issues [-h] --report REPORT --run-url RUN_URL

File one issue per certificate that did not reconcile (#1250, #1339).

options:
  -h, --help         show this help message and exit
  --report REPORT
  --run-url RUN_URL
""",
    "commits": """\
usage: belt commits [-h] {message} ...

Hold commits to the org's commit canon (committed)

positional arguments:
  {message}
    message   check the one message ORG_COMMIT_MSG_FILE names

options:
  -h, --help  show this help message and exit
""",
    "commits message": """\
usage: belt commits message [-h]

options:
  -h, --help  show this help message and exit
""",
    "coverage-adopt": """\
usage: belt coverage-adopt [-h] {start,write}

coverage:adopt's steps either side of the repository's test

positional arguments:
  {start,write}

options:
  -h, --help     show this help message and exit
""",
    "coverage-measure": """\
usage: belt coverage-measure [-h]
                             [label]
                             [{all,reports,probe,pgrx,pgrx-majors,rust-branches,rust-export}]

Measure statement coverage, one line per language leg (#652, #2191).

positional arguments:
  label                 the caller's name
  {all,reports,probe,pgrx,pgrx-majors,rust-branches,rust-export}

options:
  -h, --help            show this help message and exit
""",
    "coverage-merge": """\
usage: belt coverage-merge [-h] ROWS_DIR RUN_DIR

Gather the rows

positional arguments:
  ROWS_DIR
  RUN_DIR

options:
  -h, --help  show this help message and exit
""",
    "dco": """\
usage: belt dco [-h] [--base SHA]

lint:dco: every commit carries a sign-off matching its author.

options:
  -h, --help  show this help message and exit
  --base SHA  the commit the change is measured from, in place of origin/main
""",
    "derive-release": """\
usage: belt derive-release [-h] {facts,vex}

Derive a versioned release's facts or its VEX with stele

positional arguments:
  {facts,vex}

options:
  -h, --help   show this help message and exit
""",
    "dockerfile-bases": """\
usage: belt dockerfile-bases [-h] DOCKERFILE

Print the external base references a Dockerfile names

positional arguments:
  DOCKERFILE

options:
  -h, --help  show this help message and exit
""",
    "embedded-shell": """\
usage: belt embedded-shell [-h] [--write]

Format-check the shell embedded in `run:` blocks, and format it (#82).

options:
  -h, --help  show this help message and exit
  --write     format blocks in place
""",
    "exit-trap": """\
usage: belt exit-trap [-h] [files ...]

hold EXIT traps to the guard

positional arguments:
  files

options:
  -h, --help  show this help message and exit
""",
    "fetch-images": """\
usage: belt fetch-images [-h] IMAGE [IMAGE ...]

Fetch the container images a test needs, retrying each

positional arguments:
  IMAGE       an image's reference

options:
  -h, --help  show this help message and exit
""",
    "gain": """\
usage: belt gain [-h] --start START --start-kept START_KEPT
                 --checkpoint CHECKPOINT --reports REPORTS --legs LEGS

Judge whether a run of the signer-identity watch gained on the log.

options:
  -h, --help            show this help message and exit
  --start START
  --start-kept START_KEPT
  --checkpoint CHECKPOINT
  --reports REPORTS
  --legs LEGS
""",
    "gate-cache-key": """\
usage: belt gate-cache-key [-h] {tool,built,includes,cargo,go,mutmut} ...

Name the gate's caches: the tool cache, and what the others are made from.

positional arguments:
  {tool,built,includes,cargo,go,mutmut}
    tool                name the tool cache (#1406)
    built               say whether the job built a tool (#3460)
    includes            hold where mise keeps its copy of the canon (#3594)
    cargo               digest the compiler and the inputs the cargo caches
                        hold
    go                  digest the modules and the code the Go caches hold
    mutmut              digest the lock mutmut is built from (#3310)

options:
  -h, --help            show this help message and exit
""",
    "gate-config": """\
usage: belt gate-config [-h] directory

Write the mise config the gate starts the belt's own checks under (#3550).

positional arguments:
  directory   where to write, made if absent

options:
  -h, --help  show this help message and exit
""",
    "own-config": """\
usage: belt own-config [-h] ...

Start a command where mise reads the repository's own config (#3550).

positional arguments:
  command     what to run

options:
  -h, --help  show this help message and exit
""",
    "gate-cache-key built": """\
usage: belt gate-cache-key built [-h]

options:
  -h, --help  show this help message and exit
""",
    "gate-cache-key includes": """\
usage: belt gate-cache-key includes [-h]

options:
  -h, --help  show this help message and exit
""",
    "lazy-tool": """\
usage: belt lazy-tool [-h] {cargo-fuzz,cargo-mutants,gobco,gomu,govulncheck}

Have one of the belt's lazy tools installed, for a job that caches it (#3611).

positional arguments:
  {cargo-fuzz,cargo-mutants,gobco,gomu,govulncheck}
                        its command

options:
  -h, --help            show this help message and exit
""",
    "fresh-sources": """\
usage: belt fresh-sources [-h] [--library]

Give a restored cargo `target`'s sources the times cargo must judge them by.

options:
  -h, --help  show this help message and exit
  --library   age the fuzz toolchain's library source, and no file of the
              repository
""",
    "fuzz-search-rust": """\
usage: belt fuzz-search-rust [-h] {build} ...

Run the scheduled Rust fuzz search

positional arguments:
  {build}
    build     make the builds a search starts from, and search nothing

options:
  -h, --help  show this help message and exit
""",
    "fuzz-search-rust build": """\
usage: belt fuzz-search-rust build [-h]

options:
  -h, --help  show this help message and exit
""",
    "gate-cache-key cargo": """\
usage: belt gate-cache-key cargo [-h] [--own-crates]

options:
  -h, --help    show this help message and exit
  --own-crates  name the code of the workspace's own crates in `content`
                (#3934)
""",
    "gate-cache-key go": """\
usage: belt gate-cache-key go [-h]

options:
  -h, --help  show this help message and exit
""",
    "gate-cache-key mutmut": """\
usage: belt gate-cache-key mutmut [-h]

options:
  -h, --help  show this help message and exit
""",
    "gate-cache-key tool": """\
usage: belt gate-cache-key tool [-h] name

positional arguments:
  name        the cache's hand-moved name (#1165)

options:
  -h, --help  show this help message and exit
""",
    "gate-shard": """\
usage: belt gate-shard [-h] {plan,union,deal,belt-lints,run} ...

Plan the gate's runners, and run one

positional arguments:
  {plan,union,deal,belt-lints,run}
    plan                write the plan to GITHUB_OUTPUT
    union               hold every shard's share
    deal                print each lint shard's hand
    belt-lints          run a shard's lints of belt tools
    run                 run one row

options:
  -h, --help            show this help message and exit
""",
    "gate-shard belt-lints": """\
usage: belt gate-shard belt-lints [-h] SHARD OF

positional arguments:
  SHARD
  OF

options:
  -h, --help  show this help message and exit
""",
    "gate-shard deal": """\
usage: belt gate-shard deal [-h] OF [SHARD]

positional arguments:
  OF
  SHARD

options:
  -h, --help  show this help message and exit
""",
    "gate-shard plan": """\
usage: belt gate-shard plan [-h] [LEG]

positional arguments:
  LEG

options:
  -h, --help  show this help message and exit
""",
    "gate-shard run": """\
usage: belt gate-shard run [-h] {lint,test,properties} task SHARD OF FIRST

positional arguments:
  {lint,test,properties}
  task
  SHARD
  OF
  FIRST

options:
  -h, --help            show this help message and exit
""",
    "gate-shard union": """\
usage: belt gate-shard union [-h] REPORTS_DIR

positional arguments:
  REPORTS_DIR

options:
  -h, --help   show this help message and exit
""",
    "generate-pgrx-upgrade": """\
usage: belt generate-pgrx-upgrade [-h] --repo REPO --version VERSION
                                  [--prev-manifest PREV_MANIFEST]

Derive and prove the Release PR's pgrx upgrade scripts

options:
  -h, --help            show this help message and exit
  --repo REPO           the workflow's own repository
  --version VERSION     the bumped version, no v
  --prev-manifest PREV_MANIFEST
                        the pre-bump manifest version
""",
    "git-decoy": """\
usage: belt git-decoy [-h] {plant,run} ...

Run a test suite with git pointed at a decoy repository (#1463).

positional arguments:
  {plant,run}
    plant      make the decoy repository in DIR
    run        run CMD with git aimed at the decoy

options:
  -h, --help   show this help message and exit
""",
    "git-decoy plant": """\
usage: belt git-decoy plant [-h] decoy

positional arguments:
  decoy

options:
  -h, --help  show this help message and exit
""",
    "git-decoy run": """\
usage: belt git-decoy run [-h] decoy ...

positional arguments:
  decoy
  command

options:
  -h, --help  show this help message and exit
""",
    "go-lint": """\
usage: belt go-lint [-h] [--fix]

lint:go and fix:go: golangci-lint over every tracked Go module.

options:
  -h, --help  show this help message and exit
  --fix
""",
    "go-test-exec": """\
usage: belt go-test-exec [-h] binary ...

The program `go` runs each binary through under a measured run (#1651).

positional arguments:
  binary      the binary go built
  arguments   its arguments

options:
  -h, --help  show this help message and exit
""",
    "go-tidy": """\
usage: belt go-tidy [-h] [--fix]

lint:go-tidy and fix:go-tidy: every Go module's go.mod matches its source.

options:
  -h, --help  show this help message and exit
  --fix
""",
    "image-notices": """\
usage: belt image-notices [-h] IMAGE

Refuse an image that lacks the licence texts it owes

positional arguments:
  IMAGE       an image the daemon holds

options:
  -h, --help  show this help message and exit
""",
    "include-pin": """\
usage: belt include-pin [-h] ref

Hold the belt a repository includes to the canon commit its gate pins (#3459).

positional arguments:
  ref         the commit the gate stub pins the canon at

options:
  -h, --help  show this help message and exit
""",
    "glibc-floor": """\
usage: belt glibc-floor [-h] PKGROOT FLOOR

Hold a packaged pgrx library to the glibc its class promises

positional arguments:
  PKGROOT
  FLOOR

options:
  -h, --help  show this help message and exit
""",
    "inventory-plan": """\
usage: belt inventory-plan [-h] CRATE_DIR MAJOR

Run the step

positional arguments:
  CRATE_DIR
  MAJOR

options:
  -h, --help  show this help message and exit
""",
    "levels-publish": """\
usage: belt levels-publish [-h] --investigate {0,4}

Publish the measured levels to this repository's levels branch.

options:
  -h, --help           show this help message and exit
  --investigate {0,4}  stele level's status: 4 is a cell that says less than
                       it did because the run could not see
""",
    "manifest-version": """\
usage: belt manifest-version [-h] version

Refuse a release whose version is not its workspace's

positional arguments:
  version     the version released, without its leading v

options:
  -h, --help  show this help message and exit
""",
    "matrix": """\
usage: belt matrix [-h]
                   {targets,pgrx-extension,pgrx-images,base-images,oci-image} ...

Plan a release class's build matrix

positional arguments:
  {targets,pgrx-extension,pgrx-images,base-images,oci-image}
    targets             a binary class's targets
    pgrx-extension      a pgrx extension's cells
    pgrx-images         the pgrx images
    base-images         the base images
    oci-image           an image's arches

options:
  -h, --help            show this help message and exit
""",
    "matrix base-images": """\
usage: belt matrix base-images [-h] MAPPING

positional arguments:
  MAPPING

options:
  -h, --help  show this help message and exit
""",
    "matrix oci-image": """\
usage: belt matrix oci-image [-h]

options:
  -h, --help  show this help message and exit
""",
    "matrix pgrx-extension": """\
usage: belt matrix pgrx-extension [-h] MAPPING REQUEST

positional arguments:
  MAPPING
  REQUEST

options:
  -h, --help  show this help message and exit
""",
    "matrix pgrx-images": """\
usage: belt matrix pgrx-images [-h] REQUEST

positional arguments:
  REQUEST

options:
  -h, --help  show this help message and exit
""",
    "matrix targets": """\
usage: belt matrix targets [-h] CLASS REQUEST

positional arguments:
  CLASS
  REQUEST

options:
  -h, --help  show this help message and exit
""",
    "limited": """\
usage: belt limited [-h] [--scope] [--data DATA] [--capped CAPPED]
                    [--limits LIMITS] [--order ORDER]
                    program ...

Run a program under a memory cap and a CPU limit it learns (#3211, #3173).

positional arguments:
  program          the program
  arguments        its arguments

options:
  -h, --help       show this help message and exit
  --scope          ready the scope this is the first process of
  --data DATA      the most memory it can use, in bytes
  --capped CAPPED  the file that takes each run the cap ended
  --limits LIMITS  the run's directory of CPU times, to learn and hold the
                   program's
  --order ORDER    nextest's configuration of the run, to take the program's
                   place in
""",
    "measured": """\
usage: belt measured [-h] ...

Run a repository's test command, measured where it runs (#1667).

positional arguments:
  command     the test command

options:
  -h, --help  show this help message and exit
""",
    "mint-doi": """\
usage: belt mint-doi [-h] --pipeline PIPELINE

Deposit the released source on Zenodo and publish its version DOI.

options:
  -h, --help           show this help message and exit
  --pipeline PIPELINE  the description's sentence on how the release was built
                       and proven
""",
    "mutants-go": """\
usage: belt mutants-go [-h] {listing,gate,verdict} ...

Run this shard's Go mutants

positional arguments:
  {listing,gate,verdict}
    listing             say which of the gate's runners to start, for
                        GITHUB_OUTPUT
    gate                run this shard of the mutants a change touches
    verdict             judge every shard's report

options:
  -h, --help            show this help message and exit
""",
    "mutants-go listing": """\
usage: belt mutants-go listing [-h] runners

positional arguments:
  runners     the most runners to start

options:
  -h, --help  show this help message and exit
""",
    "mutants-go gate": """\
usage: belt mutants-go gate [-h]

options:
  -h, --help  show this help message and exit
""",
    "mutants-go verdict": """\
usage: belt mutants-go verdict [-h] [--gate] directory

positional arguments:
  directory   where the shards' reports are

options:
  -h, --help  show this help message and exit
  --gate      the gate's shards
""",
    "mutants-python": """\
usage: belt mutants-python [-h] {gate,listing,build} ...

Run this shard's Python mutants

positional arguments:
  {gate,listing,build}
    gate                judge the functions the change touches
    listing             count the mutants the gate judges, for GITHUB_OUTPUT
    build               fill the directory the runs start from, and judge
                        nothing

options:
  -h, --help            show this help message and exit
""",
    "mutants-python build": """\
usage: belt mutants-python build [-h]

options:
  -h, --help  show this help message and exit
""",
    "mutants-python gate": """\
usage: belt mutants-python gate [-h]

options:
  -h, --help  show this help message and exit
""",
    "mutants-python listing": """\
usage: belt mutants-python listing [-h] runners

positional arguments:
  runners     the most runners it may start

options:
  -h, --help  show this help message and exit
""",
    "mutants-rust": """\
usage: belt mutants-rust [-h] {gate,listing,build} ...

Run this shard's Rust mutants

positional arguments:
  {gate,listing,build}
    gate                judge the lines the change touches
    listing             count the mutants the gate judges, for GITHUB_OUTPUT
    build               make the build the runs start from, and judge nothing

options:
  -h, --help            show this help message and exit
""",
    "mutants-rust build": """\
usage: belt mutants-rust build [-h]

options:
  -h, --help  show this help message and exit
""",
    "mutants-rust gate": """\
usage: belt mutants-rust gate [-h]

options:
  -h, --help  show this help message and exit
""",
    "mutants-rust listing": """\
usage: belt mutants-rust listing [-h] runners

positional arguments:
  runners     the most runners it may start

options:
  -h, --help  show this help message and exit
""",
    "mutants-typescript": """\
usage: belt mutants-typescript [-h] {listing,gate,verdict,disk} ...

The TypeScript mutation leg: would the suite fail? (#1358, #2977).

positional arguments:
  {listing,gate,verdict,disk}
    listing             count the mutants the gate judges, for GITHUB_OUTPUT
    gate                run this shard's tests on what the change adds
    verdict             judge every gate runner's result
    disk                say what is on the disk

options:
  -h, --help            show this help message and exit
""",
    "mutants-typescript disk": """\
usage: belt mutants-typescript disk [-h]

options:
  -h, --help  show this help message and exit
""",
    "mutants-typescript gate": """\
usage: belt mutants-typescript gate [-h]

options:
  -h, --help  show this help message and exit
""",
    "mutants-typescript listing": """\
usage: belt mutants-typescript listing [-h]

options:
  -h, --help  show this help message and exit
""",
    "mutants-typescript verdict": """\
usage: belt mutants-typescript verdict [-h] directory

positional arguments:
  directory   where the runners' results are

options:
  -h, --help  show this help message and exit
""",
    "mutation-pragmas": """\
usage: belt mutation-pragmas [-h] [FILE ...]

Judge every pragma comment in the named files

positional arguments:
  FILE

options:
  -h, --help  show this help message and exit
""",
    "mutation-totals": """\
usage: belt mutation-totals [-h] <directory of per-shard summaries> <language>

State the one answer across a language's mutation shards

positional arguments:
  <directory of per-shard summaries>
                        the downloaded artifacts, one subdirectory per shard
  <language>            the leg whose rows are read

options:
  -h, --help            show this help message and exit
""",
    "pg-schema": """\
usage: belt pg-schema [-h] {check,write}

Check or write the schema snapshot

positional arguments:
  {check,write}

options:
  -h, --help     show this help message and exit
""",
    "cell-notices": """\
usage: belt cell-notices [-h] --crate-dir CRATE_DIR --pg PG
                         --arch {amd64,arm64} --stage STAGE

Fill one pgrx-extension cell's licence notices

options:
  -h, --help            show this help message and exit
  --crate-dir CRATE_DIR
  --pg PG
  --arch {amd64,arm64}
  --stage STAGE
""",
    "pgrx-images": """\
usage: belt pgrx-images [-h] {stage,prove} ...

Stage and name the pgrx artifact image's inputs (#1381).

positional arguments:
  {stage,prove}

options:
  -h, --help     show this help message and exit
""",
    "pgrx-images prove": """\
usage: belt pgrx-images prove [-h] --image IMAGE --record RECORD --pg PG
                              --canon CANON --staged STAGED

options:
  -h, --help       show this help message and exit
  --image IMAGE
  --record RECORD
  --pg PG
  --canon CANON
  --staged STAGED
""",
    "pgrx-images stage": """\
usage: belt pgrx-images stage [-h] --version VERSION --crate-dir CRATE_DIR
                              --pg PG [--tarballs TARBALLS] [--out OUT]

options:
  -h, --help            show this help message and exit
  --version VERSION
  --crate-dir CRATE_DIR
  --pg PG
  --tarballs TARBALLS
  --out OUT
""",
    "pgrx-test": """\
usage: belt pgrx-test [-h] [--cell]

the pgrx extension's own suite

options:
  -h, --help  show this help message and exit
  --cell      run the one major MISE_TASK_MATRIX names
""",
    "plpgsql-coverage": """\
usage: belt plpgsql-coverage [-h] {collect,totals} ...

Collect a database's PL/pgSQL coverage

positional arguments:
  {collect,totals}
    collect         write the teardown's report
    totals          total the reports

options:
  -h, --help        show this help message and exit
""",
    "plpgsql-coverage collect": """\
usage: belt plpgsql-coverage collect [-h] CONNINFO [CLIENT ...]

positional arguments:
  CONNINFO
  CLIENT      after --: the client to run

options:
  -h, --help  show this help message and exit
""",
    "plpgsql-coverage totals": """\
usage: belt plpgsql-coverage totals [-h] LABEL REPORT

positional arguments:
  LABEL
  REPORT

options:
  -h, --help  show this help message and exit
""",
    "previous-release": """\
usage: belt previous-release [-h] {fetch,guard} ...

The pgrx release path's one answer to "which release came before?" (#1592).

positional arguments:
  {fetch,guard}

options:
  -h, --help     show this help message and exit
""",
    "previous-release fetch": """\
usage: belt previous-release fetch [-h] --repo REPO --version VERSION
                                   --crate-dir CRATE_DIR --pg PG --arch ARCH
                                   --tarball TARBALL --dest DEST

options:
  -h, --help            show this help message and exit
  --repo REPO
  --version VERSION
  --crate-dir CRATE_DIR
  --pg PG
  --arch ARCH
  --tarball TARBALL
  --dest DEST
""",
    "previous-release guard": """\
usage: belt previous-release guard [-h] --repo REPO --version VERSION
                                   --crate-dir CRATE_DIR

options:
  -h, --help            show this help message and exit
  --repo REPO
  --version VERSION
  --crate-dir CRATE_DIR
""",
    "property-runner": """\
usage: belt property-runner [-h] {gate,audit,fuzz} ...

Run the property files

positional arguments:
  {gate,audit,fuzz}
    gate             as test:python-properties
    audit            as audit:python-properties
    fuzz             as audit:python-fuzz

options:
  -h, --help         show this help message and exit
""",
    "property-runner audit": """\
usage: belt property-runner audit [-h] FILE [FILE ...]

positional arguments:
  FILE

options:
  -h, --help  show this help message and exit
""",
    "property-runner gate": """\
usage: belt property-runner gate [-h] FILE [FILE ...]

positional arguments:
  FILE

options:
  -h, --help  show this help message and exit
""",
    "propose-fuzz-corpus": """\
usage: belt propose-fuzz-corpus [-h] {handover,plan,propose} ...

Propose what the scheduled fuzz search kept as a PR

positional arguments:
  {handover,plan,propose}
    handover            (a fuzz runner) say what it hands on
    plan                (propose) work out the proposal
    propose             rebuild the PR, or close it

options:
  -h, --help            show this help message and exit
""",
    "propose-fuzz-corpus handover": """\
usage: belt propose-fuzz-corpus handover [-h]

options:
  -h, --help  show this help message and exit
""",
    "propose-fuzz-corpus plan": """\
usage: belt propose-fuzz-corpus plan [-h]

options:
  -h, --help  show this help message and exit
""",
    "propose-fuzz-corpus propose": """\
usage: belt propose-fuzz-corpus propose [-h]

options:
  -h, --help  show this help message and exit
""",
    "propose-mise-lock": """\
usage: belt propose-mise-lock [-h] {plan,propose,plan-follow,follow} ...

Propose the lock the lock audit wrote as a PR

positional arguments:
  {plan,propose,plan-follow,follow}
    plan                say whether there is anything to write
    propose             rebuild the PR, or close it
    plan-follow         say whether a pull request needs a lock
    follow              add the lock to that pull request

options:
  -h, --help            show this help message and exit
""",
    "propose-mise-lock plan": """\
usage: belt propose-mise-lock plan [-h]

options:
  -h, --help  show this help message and exit
""",
    "propose-mise-lock follow": """\
usage: belt propose-mise-lock follow [-h]

options:
  -h, --help  show this help message and exit
""",
    "propose-mise-lock plan-follow": """\
usage: belt propose-mise-lock plan-follow [-h]

options:
  -h, --help  show this help message and exit
""",
    "propose-mise-lock propose": """\
usage: belt propose-mise-lock propose [-h]

options:
  -h, --help  show this help message and exit
""",
    "publish-npm": """\
usage: belt publish-npm [-h] NAME@VERSION

Publish argv's one package from the job's environment

positional arguments:
  NAME@VERSION

options:
  -h, --help    show this help message and exit
""",
    "python-properties": """\
usage: belt python-properties [-h] {gate,audit,fuzz}

Run the property files

positional arguments:
  {gate,audit,fuzz}

options:
  -h, --help         show this help message and exit
""",
    "registry": """\
usage: belt registry [-h] {push,assemble,tag} ...

Push, assemble and tag release images on the registry, by digest.

positional arguments:
  {push,assemble,tag}
    push               build and push by digest, untagged
    assemble           assemble and push the index by digest
    tag                tag each gated digest (UNTRUSTED_IMAGES)

options:
  -h, --help           show this help message and exit
""",
    "registry assemble": """\
usage: belt registry assemble [-h] --digests DIGESTS --tag TAG

options:
  -h, --help         show this help message and exit
  --digests DIGESTS  per-architecture digests
  --tag TAG          the version the index is for
""",
    "registry push": """\
usage: belt registry push [-h] --image IMAGE --file FILE --context CONTEXT
                          --digests DIGESTS [--metadata-file METADATA_FILE]
                          (--arch ARCH | --pg PG) [--platform PLATFORM]
                          [--tag TAG]

options:
  -h, --help            show this help message and exit
  --image IMAGE         fully-qualified, lowercase
  --file FILE           the Dockerfile
  --context CONTEXT     the build context
  --digests DIGESTS     directory for the record
  --metadata-file METADATA_FILE
                        where buildx writes its metadata; by default a private
                        temporary directory's, made for the run
  --arch ARCH           one native per-architecture image
  --pg PG               a pgrx artifact index for this major
  --platform PLATFORM   buildx platforms (with --pg)
  --tag TAG             the tag name the record carries (with --pg)
""",
    "registry tag": """\
usage: belt registry tag [-h]

options:
  -h, --help  show this help message and exit
""",
    "regression-count": """\
usage: belt regression-count [-h] [--repo REPO] [--rev REV] [--since SINCE]
                             [--until UNTIL] [--recent RECENT]
                             [--summary SUMMARY]

Sort a repository's `fix` commits by whether a test came with them.

options:
  -h, --help         show this help message and exit
  --repo REPO
  --rev REV          the branch tip to walk
  --since SINCE      window start, any git date
  --until UNTIL      window end, any git date
  --recent RECENT    the summary lists fixes since this
  --summary SUMMARY  append markdown here (default: $GITHUB_STEP_SUMMARY)
""",
    "release-planned": """\
usage: belt release-planned [-h] [planned]

A release commit lands on the commit it was planned at

positional arguments:
  planned     write release, true or false, to GITHUB_OUTPUT

options:
  -h, --help  show this help message and exit
""",
    "burn-records": """\
usage: belt burn-records [-h] {tags,fix-forward} ...

Read the burn records, or complete the ones a release fixed

positional arguments:
  {tags,fix-forward}
    tags              print the tags that burned
    fix-forward       name each pending burn's fix

options:
  -h, --help          show this help message and exit
""",
    "burn-records fix-forward": """\
usage: belt burn-records fix-forward [-h]

options:
  -h, --help  show this help message and exit
""",
    "burn-records tags": """\
usage: belt burn-records tags [-h]

options:
  -h, --help  show this help message and exit
""",
    "release-pr": """\
usage: belt release-pr [-h] {open,close} ...

Keep exactly one Release PR, or none

positional arguments:
  {open,close}
    open        execute the release plan and open its PR
    close       close a Release PR left with nothing to release

options:
  -h, --help    show this help message and exit
""",
    "release-pr close": """\
usage: belt release-pr close [-h]

options:
  -h, --help  show this help message and exit
""",
    "release-pr open": """\
usage: belt release-pr open [-h]

options:
  -h, --help  show this help message and exit
""",
    "repo-baseline": """\
usage: belt repo-baseline [-h] {check,apply}

Apply or drift-check the repository settings baseline across the org.

positional arguments:
  {check,apply}

options:
  -h, --help     show this help message and exit
""",
    "rust-lint": """\
usage: belt rust-lint [-h] {lint,clippy,fix} ...

Lint or fix every Rust workspace

positional arguments:
  {lint,clippy,fix}
    lint             clippy and rustfmt, read-only
    clippy           clippy alone, read-only
    fix              clippy and rustfmt, writing

options:
  -h, --help         show this help message and exit
""",
    "rust-lint clippy": """\
usage: belt rust-lint clippy [-h]

options:
  -h, --help  show this help message and exit
""",
    "rust-lint fix": """\
usage: belt rust-lint fix [-h]

options:
  -h, --help  show this help message and exit
""",
    "rust-lint lint": """\
usage: belt rust-lint lint [-h]

options:
  -h, --help  show this help message and exit
""",
    "rust-properties": """\
usage: belt rust-properties [-h] {lint,audit}

Hold proptest to the belt's seed

positional arguments:
  {lint,audit}

options:
  -h, --help    show this help message and exit
""",
    "shard-times": """\
usage: belt shard-times [-h] {merge,go} ...

Keep each unit's measured time

positional arguments:
  {merge,go}
    merge     keep this run's times over the stored
    go        copy go test's output and time it

options:
  -h, --help  show this help message and exit
""",
    "shard-times go": """\
usage: belt shard-times go [-h] OUT

positional arguments:
  OUT

options:
  -h, --help  show this help message and exit
""",
    "shard-times merge": """\
usage: belt shard-times merge [-h] REPORTS_DIR TIMES

positional arguments:
  REPORTS_DIR
  TIMES

options:
  -h, --help   show this help message and exit
""",
    "shell": """\
usage: belt shell [-h] {lint,fix}

the tracked shell is formatted and linted at the org's config

positional arguments:
  {lint,fix}

options:
  -h, --help  show this help message and exit
""",
    "sql-lint": """\
usage: belt sql-lint [-h] {fix,lint}

sqlfluff over the repository's own SQL

positional arguments:
  {fix,lint}

options:
  -h, --help  show this help message and exit
""",
    "standing-issue": """\
usage: belt standing-issue [-h] --workflow WORKFLOW --run-id RUN_ID --ref REF
                           [--default-branch DEFAULT_BRANCH]
                           [--findings FINDINGS]

Keep exactly one standing issue, and report a scheduled run (#1887).

options:
  -h, --help            show this help message and exit
  --workflow WORKFLOW
  --run-id RUN_ID
  --ref REF
  --default-branch DEFAULT_BRANCH
  --findings FINDINGS
""",
    "stele-findings": """\
usage: belt stele-findings [-h] {assert} ...

Run a stele assertion as findings

positional arguments:
  {assert}
    assert    run stele assert TARGET

options:
  -h, --help  show this help message and exit
""",
    "stele-findings assert": """\
usage: belt stele-findings assert [-h] TARGET [ARGUMENT ...]

positional arguments:
  TARGET
  ARGUMENT    after --: stele's own arguments

options:
  -h, --help  show this help message and exit
""",
    "step-output": """\
usage: belt step-output [-h] {text,lines} ...

Write a step's outputs from stdin

positional arguments:
  {text,lines}
    text        stdin is one output's value
    lines       stdin holds name=value lines

options:
  -h, --help    show this help message and exit
""",
    "step-output text": """\
usage: belt step-output text [-h] [--variable] NAME

positional arguments:
  NAME

options:
  -h, --help  show this help message and exit
  --variable  set a variable of the job instead
""",
    "step-output lines": """\
usage: belt step-output lines [-h] NAME [NAME ...]

positional arguments:
  NAME

options:
  -h, --help  show this help message and exit
""",
    "surface-record": """\
usage: belt surface-record [-h] {fix,lint}

Write the canon's compatibility record, or check it

positional arguments:
  {fix,lint}

options:
  -h, --help  show this help message and exit
""",
    "tracks": """\
usage: belt tracks [-h] {fix,lint}

Render the four SLSA track tables, or check them

positional arguments:
  {fix,lint}

options:
  -h, --help  show this help message and exit
""",
    "typescript-properties": """\
usage: belt typescript-properties [-h] {audit,gate}

A repository's fast-check properties, under the belt's seed (#1549).

positional arguments:
  {audit,gate}

options:
  -h, --help    show this help message and exit
""",
    "verdict": """\
usage: belt verdict [-h] --exit-code EXIT_CODE --report REPORT
                    --saved {true,false}

Judge one leg of the signer-identity watch (#1339).

options:
  -h, --help            show this help message and exit
  --exit-code EXIT_CODE
  --report REPORT
  --saved {true,false}
""",
    "build-go-commands": """\
usage: belt build-go-commands [-h] target

Run the step

positional arguments:
  target      the leg's, as <goos>-<goarch>

options:
  -h, --help  show this help message and exit
""",
    "vex-decisions": """\
usage: belt vex-decisions [-h] --before BEFORE --store STORE out

The VEX decisions vex-attest signs this run, as stele's arguments.

positional arguments:
  out              the file stele's arguments go to

options:
  -h, --help       show this help message and exit
  --before BEFORE  the push's before-sha
  --store STORE    the attestation store
""",
}


def text(line: str) -> str:
    """Write a command line's whole help.

    Returns:
        HELP's text, or the one RULES' sentence stands in.

    """
    if line in HELP:
        return HELP[line]
    return (
        f"usage: belt {line} [-h]\n\n"
        f"{RULES[line]}\n\n"
        "options:\n  -h, --help  show this help message and exit\n"
    )


@pytest.mark.parametrize("line", [*RULES, *HELP])
def test_help(
    line: str, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The whole help, status 0, asked for by the arguments given alone.

    The process's own arguments ask for none, so a command that reads
    them in place of the ones it was called with prints no help.
    """
    monkeypatch.setenv("COLUMNS", "80")
    monkeypatch.setattr(sys, "argv", ["belt"])
    name, *mode = line.split()
    command = launcher.found(name)
    assert command is not None
    with pytest.raises(SystemExit) as ended:
        command.main([*mode, "--help"])
    assert (ended.value.code, capfd.readouterr()) == (0, (text(line), ""))
