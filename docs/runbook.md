# Release runbook

The operating manual for the pipeline [`release.md`](release.md) specifies.
That document says what is true and why; this one says what to type. It is
written for two moments: wiring a repository in, and a release going wrong.

## Wiring in a repository

### Versioned (has releases, versions, tags)

1. **The canon's files.** Copy
   [`scaffold/.github/canon.toml`](../scaffold/.github/canon.toml) to
   `.github/canon.toml`,
   [`workflow-templates/ci.yml`](../workflow-templates/ci.yml) to
   `.github/workflows/ci.yml`, and from [`scaffold/`](../scaffold/)
   `mise.toml` and `.config/mise/conf.d/canon.toml`, each to the path it
   has there. These three are generated files, copied this once by hand:
   the canon pin on the workflow's `uses:` line is the one a clone's
   belt is fetched at, so write its commit in place of each `<sha>` in
   `mise.toml`, and mise starts no task of the belt's without the
   settings (#3598). `git add` an empty `mise.<env>.toml` for each
   environment the repository needs (`scaffold/README.md`), which `fix`
   fills. Name the default branch in `canon.toml` and give it a table
   for each workflow the repository runs (step 2). `git add` them, run
   `MISE_LOCKED=0 mise run belt -- lock-follow` and the once-per-clone
   lines of `CONTRIBUTING.md`, requirement 1, then `mise run fix`:
   it writes every workflow, `.claude/settings.json`,
   `.config/mise/conf.d/canon.toml`, `.editorconfig`,
   `.github/CODEOWNERS`, `.miserc.toml`, `mise.linux.toml`,
   `lefthook.yml`, `renovate.json`, `mise.toml` and each environment's
   file down to the marker line (#3860), `CLAUDE.md`'s code-standard
   section and, once `REUSE.toml` declares a licence,
   `SECURITY-INSIGHTS.yml`. An `.editorconfig` or a mise config the
   repository already has is left until it holds the line `fix` prints,
   above the part that is its own. A `renovate.json` it already has is
   its own, and has to extend the org preset, by the line `fix` prints
   where it does not (#3884). `git add` what it wrote, and lock the
   environments, as requirement 1 says. From then on `lint:canon-files`
   holds the canon's part of each to its master: change `canon.toml` and
   run `mise run fix`, never that part.

   The rest is the repository's own, copied once from
   [`scaffold/`](../scaffold/), whose `README.md` has the list.
   A repo with JavaScript or TypeScript also copies `biome.json.stub` to
   the root as `biome.json` and names the frameworks it uses in
   `linter.domains` — the .stub suffix for the same nested-config reason
   as `REUSE.toml.stub` below (#695). No `committed.toml`: the commit
   canon is delivered (#576), and a repo that restricts scopes names
   them in `mise.toml`'s `ORG_COMMIT_SCOPES`. The belt allows `deps` and
   `canon`, the scopes the canon writes, itself, so a list need not name
   them. If the repository is citable (its release stub passes
   `mint-doi: true`), render `CITATION.cff` with `mise run fix:citation`
   once that stub is tracked — derived from `REUSE.toml`, enforced by
   `lint:citation`, never hand-filled (#316), and refused in a repository
   that mints none (#3886). Copy `CHANGELOG.md` to the root too: the release
   path derives its notes into a root changelog and refuses when there
   is none, on `main`, after the merge (#742). Take the stub
   **verbatim** rather than writing a preamble — the deriver reads a
   version inside an `h2` as that version's section, so an invented
   heading that merely mentions one fails with "already carries a
   section for" a version the file does not have.

2. Add the versioned repository's tables to `.github/canon.toml`, each
   named for its file in
   [`workflow-templates/`](../workflow-templates/): `release.yml`,
   `publish.yml` and `level.yml` — **the publish.yml filename is
   load-bearing**: both registries pin it, renaming it breaks trusted
   publishing with nothing local going red. Add `scorecard.yml` and
   `dependency-review.yml` too, and `source-attest.yml` — the repo's
   source-signing identity, live (docs/source-track.md); every repo
   joining the org carries it, created or transferred alike. It needs
   the `source-attest` environment holding `SOURCE_RULES_TOKEN` before
   its first run, and a genesis dispatch to found its chain — the
   activation checklist in `source-track.md` is the sequence, including
   the one expected red run. Seed the notes ref while at it:
   `git notes add -m "source-track: notes ref seeded" HEAD && git push
   origin refs/notes/commits`.

3. Declare the artifact classes as `classes` in `canon.toml`'s
   `[workflows."publish.yml"]` table, and the tracks as `tracks` in its
   `[workflows."level.yml"]` one. Classes are comma-separated, any
   subset, and each row's extra inputs are keys of the same table:

   | Class | Extra inputs | Caller build inputs (mise.toml) |
   | --- | --- | --- |
   | `rust-crate` | none | `rust` |
   | `rust-binary` | `binary-targets`, `binary-smoke-test` | `rust`, `cargo-auditable` |
   | `go-binary` | `go-targets`, `go-smoke-test` | `go` |
   | `oci-image` | `dockerfile`, `context`, `smoke-test`, and `binary-crate` **or** `prepare` | `rust`, `cargo-auditable` when either is declared |
   | `wasm-npm` | `crate-dir`, `npm-scope` | `rust`, `aqua:rustwasm/wasm-pack`, `node`, `wasm-bindgen` (must equal the crate `Cargo.lock` holds), `binaryen` (its program is `wasm-opt`) |
   | `pgrx-extension` | `extension-crate-dir`, `pg-majors`, `extension-smoke-test` | `rust`, `cargo:cargo-pgrx` (must equal the pgrx crate dep, under that key), `cargo-auditable` |
   | `source-archive` | none — the artifact is the tagged tree itself | — |

   The oci-image row is the one to read twice: the class compiles
   nothing on its own, and a Dockerfile that compiles is the failure
   mode (#295). A Rust-backed image DECLARES its crate — `binary-crate:
   crates/<name>` — and the class builds it through the rust-binary
   class's own definition, installing the binaries at
   `<context>/dist/<name>` for the Dockerfile to COPY. `prepare` is the
   escape for materialisation a declaration cannot express, the two are
   refused together, and either way the compile runs in the caller's own
   mise-pinned toolchain — which is why the build inputs column is not
   empty for this class and once wrongly was (#775).

   A `wasm-npm` repository pins every program its build starts, the two
   wasm-pack starts itself among them (#3963): `wasm-bindgen`
   (`github:wasm-bindgen/wasm-bindgen`) and `binaryen`
   (`github:WebAssembly/binaryen`), which brings `wasm-opt`. It pins the
   `wasm-bindgen` crate exactly in its manifest
   (`wasm-bindgen = "=<version>"`), as a pgrx repository pins `pgrx`:
   wasm-pack refuses a tool at another version than the crate's, and the
   org's Renovate preset moves the two in one pull request.

   A `wasm-npm` crate holds a smoke file, `tests/smoke.mjs` under its
   `crate-dir`, or the class refuses it before the build (#3962). The
   release runs the file on the package installed from the packed tarball,
   and the repository's gate runs the same file on the one it builds.
   [release.md](release.md) has what it is given.

   Every image's Dockerfile copies in the licence texts it owes, under
   `/usr/share/licenses/<repository>/`, or the class refuses the image
   (#3449). [release.md](release.md) has the lines to copy.

   `oci-image` is what you declare either way. What a crate-built image
   OWES differs — an `sbom-image-*` inventory a Dockerfile-only image
   does not ship — so the evidence manifest names a second class,
   `oci-image-crate`, derived from your `binary-crate` declaration
   rather than stated by you (#843). Declaring it yourself is not a
   thing: the class list above is the whole caller vocabulary.

   `source-archive` is first-class, not canon-only: it is what this
   repository publishes itself (`self-publish.yml`), built twice,
   repro-gated, signed and attached like every other class. Any repo
   whose release artifact is its tree may declare it. Its omission from
   this table once caused three wrong badge answers by inviting
   reasoning from "this repo builds nothing" (#347) — answer build,
   SBOM and signing questions from what the release publishes, never
   from a description of the repository.

4. Run `belt repo-baseline apply` — settings baseline, labels, immutable
   OIDC sub claim, and the refs each **environment** admits
   (`settings/environments.json`; an environment is a repository object
   that cannot be shared, and apply creates `publish` wherever the
   canonical entry `publish.yml` exists). Then `check` and fix any
   remaining drift it reports. The labels are the baseline's and an
   `area:` label for each scope the repository's `mise.toml` declares in
   `ORG_COMMIT_SCOPES`, so run it again when a repository declares,
   renames or drops a scope, once that is on its default branch: until
   then the Monday `org-settings` run is red on the missing label, or on
   the one left over. `apply` also deletes two sorts of label: the
   baseline's `retired_labels` (#3312), most of those GitHub makes with
   a repository, and those Dependabot made; and an `area:` label whose
   scope is no longer declared (#3570), since that prefix is the
   baseline's. One that an open issue or pull request wears is left, and
   `apply` names each number: give each what the label said another way
   (a bug has the type Bug, a renamed part its new area), take the label
   off, and run `apply` again. Any other label is the repository's own
   and is left alone.

5. A new repository takes its visibility's org security configuration
   by default; a transferred one does not, so attach it (Settings → Code
   security, or the attach call in `security/README.md`).

6. Org secrets and App installations: **nothing to do.** Every org secret
   (`RELEASE_APP_PRIVATE_KEY`, `PROPOSE_APP_PRIVATE_KEY`,
   `ZENODO_TOKEN`, `CODECOV_TOKEN`) is readable by all organisation
   repositories, and every App installation is all-repositories — a
   repository is granted them by arriving. A repository that releases
   needs one thing more, its trust policy on the tag-mint App
   ([`MAINTENANCE.md`](../MAINTENANCE.md), "A repository starts
   releasing"). There is no tick step to
   forget, which is what killed the first transferred repo's release
   with a 404 (#757). Verify only if the baseline audit reports drift.

7. Workspace shape: version via `[workspace.package]` inheritance; a pgrx
   crate is a member but **not** a default-member. Nothing names it to
   the release: the Rust classes derive it from its `pgrx` dependency and
   `pgNN` features (`docs/release.md`). The `rust-binary` class ships
   every binary of the default members, so a crate whose binaries are
   test tooling is not a default-member either (#3330).

8. `lint:release-stub` (belt) enforces 2–3 from then on: `release.yml`
   present means the stubs must be, pinned, and a root `CHANGELOG.md`
   must be tracked.

9. Grant the `owners` team write access, so `.github/CODEOWNERS`
   resolves — documentation and reviewer routing now,
   enforcement when a second maintainer flips the Code Owners toggle.

10. **Score-ready extras**, so the repository badges the day it lands:
    run `mise run coverage:adopt` to commit a `.coverage-floor` (the
    floor is DERIVED STATE, #652: the task measures the repo and writes
    `min(90, measured - 2)`, the release path re-derives it at every
    release and never lowers it, and
    the gate's `coverage:check` enforces it and refuses a hand edit as
    drift — Silver wants ≥ 80); copy
    `scaffold/REUSE.toml.stub` to the root as `REUSE.toml` (the .stub
    suffix keeps the placeholder from governing the canon's own tree —
    any file literally named REUSE.toml rules its subtree) and licence
    texts into `LICENSES/`; `lint:reuse` then proves real REUSE-spec
    compliance in the gate, before any registration; add the
    `<!-- badges:begin -->`/`<!-- badges:end -->` marker pair to the
    README and run `mise run fix:badges` — the block is derived, never
    pasted (`scaffold/README-badges.md` is the catalogue, `.badge-states`
    holds the human-step lines, `lint:badges` reddens hand drift, #316).

    Then the two registrations, each a human step ending in a
    `.badge-states` line — **and in both cases the line goes in last**,
    because `audit:badges` re-asks each issuer whether a worn shield is
    still true and fails the repo when it disagrees:

    - **REUSE**: `lint:reuse` must be green first — it proves the tree
      compliant before anyone is asked to certify it. Register at
      <https://api.reuse.software/register>: name, email, and the
      project URL **without a scheme**, `github.com/<org>/<repo>` (the
      form supplies the surrounding `git://` and `.git`; a repo named
      `.github` is fine). Confirm by email, then wait for the first
      crawl — the API answers `uninitialised` until it finishes and
      `compliant` after, about a minute. Only then set
      `reuse registered`.
    - **Best Practices**: post-transfer, since the form binds the repo
      URL. Answer it from [`best-practices.md`](best-practices.md),
      which carries the form mechanics, the automation-proposal URLs and
      the `.bestpractices.json` shortcut — so this is a review, not 190
      clicks. **Reach 100% on the passing section before** setting
      `bestpractices <BP_ID>`: the audit gates that shield on the
      issuer's `badge_percentage_0`, so an id set early publishes a
      shield that reddens the next Monday cron.

    Re-run `mise run fix:badges` after each line lands; both the Best
    Practices and OSPS Baseline shields are derived from the one id.

### Continuous (no versions — the artifact's version is its pin set)

As above, with a `[workflows."continuous.yml"]` table in
`.github/canon.toml` holding its `smoke-test`, and a
`[workflows."level.yml"]` one; no release.yml, no publish.yml, no
environment.
That is the whole wiring.

### Taking contributions under an agreement

The sign-off alone is the default, and a repository on it does nothing
here. One that also needs a contributor agreement (#3906) takes it up in
one pull request, all of it the holder's own commits, the holder being
whom the agreement is made with:

1. Write the agreement as `CLA.md` at the root. Its text is the
   repository's, read by a lawyer before anyone relies on it.

2. Name it in `.github/canon.toml`, above the tables:
   `agreement = "CLA.md"`.

3. Write `CLA-SIGNERS.md`, its table opened by the holder's row, whose
   name alone ends in a space and `(holder)`. The hash is the agreement's
   own, as `openssl dgst -sha256 -r CLA.md` prints it:

   ```markdown
   # Who has accepted the contributor agreement

   | Name | Email | Date | SHA-256 of the agreement |
   |---|---|---|---|
   | Ada Lovelace (holder) | <ada@example.org> | 2027-01-31 | `<hash>` |
   ```

   Keep the table last in the file, so that a contributor's row can be
   added at its end.

From then on `lint:agreement` holds every pull request's authors to the
record. Contributors add their own rows, by the two commands in
`CONTRIBUTING.md`, "Contributor agreement". What a pull request is held
to is the base's: its key, its `CLA.md`, its record and its holder, so
none of them can be rewritten by the change they judge. The record only
grows, and a row lost or changed is red on the merge queue's run too,
whoever did it. A squash's author is whoever opened the pull request, so
the queue judges no author. A push and a clone hold the record's form
alone.

To change the agreement, the holder changes `CLA.md` and adds a row of
their own for the new text below the others, by the same two commands and
with no `(holder)`; the first row stays as it is. To take the agreement
away, the holder removes `agreement` from `.github/canon.toml`, and the
two files may go with it. Either is one pull request with no one else's
commits. After a change, everyone else is asked again at their next one.

### Registries, first time only

- **crates.io**: first publish of each crate is manual
  (`cargo publish` with a token). Then per crate on crates.io: Settings →
  Trusted Publishing → repository + `publish.yml` (+ environment
  `publish`), and disable token publishing. Add the org team as owner:
  `cargo owner --add github:monumental-archive:owners <crate>` (needs a
  `change-owners`-scoped token; revoke it after).

- **npm**: packages are scoped `@monumental-archive/...` (`npm-scope`
  input). First publish is manual: `wasm-pack build --release --mode
  no-install --scope monumental-archive <crate>`, then `npm publish
  --access public` from `pkg/`. Then package Settings: Trusted Publisher
  (org / repo / `publish.yml` / `publish`, allow `npm publish`) and
  "Require 2FA and disallow tokens".

- **Zenodo**: `ZENODO_TOKEN` is an organisation secret readable by all
  organisation repositories — one production token (scopes
  `deposit:write` and `deposit:actions`), never per-repo tokens and no
  per-repo grant step. State `mint-doi = true`
  in `canon.toml`'s `publish.yml` table, `git add` the `publish.yml` that
  `mise run fix:canon-files` writes, and render `CITATION.cff` in the
  same change (`mise run fix:citation`, which writes one only where a
  tracked workflow mints — the record's licence and creators come from
  it).
  The pipeline mints the DOI **after** the release publishes — never
  the flip-switch webhook integration (no token auth). There is no
  sandbox lever (#316): every mint is a real, permanent record, the
  lab's included — a rehearsal that mints test DOIs never proves the
  DOI path.

- **Codecov**: two grants, deliberately different shapes (#316). The
  app (app.codecov.io, "Install Codecov") is installed on the org with
  **All repositories** (measured 2026-08-24) — the org-wide grant model
  every installation and org secret now follows (#751), so a
  coverage-adopting repo needs no installation step. Its cost is on the
  record rather than argued away: the installation's grant includes
  WRITE on checks, statuses and pull requests, and it now stands on
  every repo, including those (the signer, the canon) that consume
  nothing from it — an earlier draft of this document scoped it
  narrowly for exactly that reason. `audit:baseline-drift` asserts the
  setting stays where the decision put it. The upload credential is
  the org **global upload token** held once as `CODECOV_TOKEN`, readable
  by all organisation repositories (the ZENODO_TOKEN model);
  keep Codecov's "upload tokens required" setting ON, because
  tokenless ingest accepts forged reports from anyone. A leak
  pollutes only the badge feed: the gate's ratchet (`coverage:check`)
  computes locally and never reads Codecov.

  Codecov posts no pass or fail (#1532). Its defaults post
  `codecov/project` and `codecov/patch` commit statuses against a
  target it computes itself: a second coverage threshold that can
  contradict the gate's `.coverage-floor`, and that the gate cannot
  reproduce offline. The org has one threshold, the gate's; whether
  the code a pull request adds is tested is the gate's question too
  (#1432). So Codecov is the badge and the PR comment only, set once
  for every repository in Codecov's organisation default, an owner
  step (app.codecov.io -> monumental-archive -> Settings -> Global
  YAML), recorded here the way `rulesets.md` records the rulesets:
  no mirror file, no sync script.

  ```yaml
  coverage:
    status:
      project: off
      patch: off
  ```

  Validated with `curl --data-binary @<file>
  https://codecov.io/validate` (2026-11-19: `Valid!`, both keys
  `false`). The values are bare YAML booleans: edtf's former
  `.github/codecov.yml` quoted them (`'off'`), the validator rejects
  that (`must be of ['dict', 'boolean'] type`), and its statuses
  stayed on. A repository file replaces the organisation default
  rather than layering on it, so no repository carries one:
  `lint:codecov-yml` is red by name on any tracked `codecov.yml`,
  `.codecov.yml`, `codecov.yaml` or `.codecov.yaml` at the root or
  under `dev/` or `.github/`, the locations Codecov reads. This
  began with edtf's file (edtf#141), for a reason that no longer
  holds: it refused any threshold, and the org has had the floor
  since. The reason now is the one above: one threshold, the gate's.

## Cutting a release

Nothing to type. Merge conventional commits; the release PR tracks them;
**merging the release PR is the commitment point** — tag, publish, prove,
sign, attach, publish, DOI all follow. chore/ci/docs/style/test commits
alone never produce a release (by design — a caller-only change rides the
next feat/fix), but after a burned tag, whose content is still owed: then
the next push opens a Release PR for a patch.

## When something goes wrong

Rules that frame every recovery: **crates.io is yank-only; npm unpublish
closes after 72h; a pulled GHCR digest exists forever; published releases
are immutable; tags are never reused.** There is no rollback, only
roll-forward.

- **Publish run failed before anything published**: the release is still
  a draft. Fix the cause (usually in canon — bump the caller's pin), and
  re-run: `gh workflow run publish --repo <repo> --ref <tag>` — ALWAYS
  `--ref <tag>`; the guard refuses branches. Note the dispatch runs the
  caller's `publish.yml` **as committed at the tag** — if the fix changed
  the caller (pin bump), dispatch cannot pick it up and the fix ships as
  the next version instead. Delete the dead draft.

- **Half-published** (e.g. crates uploaded, release not public): every
  publish step is resumable — a crate/package/tag already on the registry
  is a completed step, not a failure. Re-dispatch on the tag and it
  converges.

- **Failed AFTER publish** (the DOI mint is the only job downstream of
  the commitment point — e.g. Zenodo down, the first mint of
  `.github@v1.20.0`): re-dispatch on the tag; attach proves the rebuilt
  bytes equal the published set and passes through the immutable release
  instead of clobbering it (#316). Releases published by a canon older
  than the converge path cannot resume past publish — their DOI rolls
  forward to the next version, which is why the canon's concept record
  starts at `.github@v1.21.0` and not `.github@v1.20.0`, and skips
  `.github@v1.22.0` (the concept-resolution redirect bug, #316). A
  dispatch runs the tree AT THE TAG, so a fix on main never reaches an
  already-tagged release: version DOIs are not contiguous by design, the
  concept DOI covers the software, and the next release carries the fix.

- **Gate red on the release PR**: fix on main; the release PR refreshes
  itself on the next push. Never edit the release branch by hand.

- **A cell of a matrix class failed**: `fail-fast: false` means the other
  cells finished; collect refused the partial set; nothing signed or
  published. Fix and roll forward — tags are immutable, so the failed
  version number is burned; ship the next one. The draft it left is
  annotated by the `burn-record` job and **stays**: it is the record of
  the burn, and `audit:drafts` reports any draft that is not
  ([`release.md`](release.md), "A draft explains itself"). The first
  release published after it completes its `Fixed forward in:` line.

- **Tag push refused: the default branch's workflows moved** (the tag
  job's `::error` begins "the push of vX.Y.Z was refused"; GitHub's text
  is "refusing to allow a GitHub App to create or update workflow …
  without `workflows` permission"). A commit changing
  `.github/workflows/` (usually a canon bump) merged after the release
  commit, and GitHub compares the new tag's workflow files with the
  default branch's tip (#1322, [`release.md`](release.md)). Nothing was
  minted and the version is not spent. A re-run alone is refused again.
  Recover, as measured on edtf v1.3.5:
  1. Land one change on the default branch that reverts every
     workflow-changing commit merged after the release commit, so that
     `git diff <release-commit> origin/<default> -- .github/workflows`
     is empty (edtf#261 reverted the canon bump; the trees were then
     equal). That merge's own release run tags the release commit, and
     so does any later run while the files stay equal, a
     `workflow_dispatch` included: the tag job looks for the release
     commit on the branch (#3008).
  2. Once the tag exists, land the reverted change again (Renovate
     reopens its own PR). Until the tag exists, "Maintain the Release
     PR" is skipped; that is expected and clears with the tag.

  Do not queue a workflow-changing merge behind a Release PR. The tag
  job reaches its push within seconds, but two queue entries merging
  seconds apart can still beat it.

- **Tag refused: the release commit itself cannot be tagged** (the tag
  job says "refusing to mint vX.Y.Z — no upgrade path …"). The release
  commit is on the default branch with no tag, and the mint is refused
  for a reason the commit carries: a pgrx upgrade script derived before
  the previous release finished publishing (#358 seam 5). Nothing was
  minted and the version is not spent. No re-run and no later commit
  changes what the release commit holds, so take it back (#3033):
  1. Revert it (`git revert <release-commit>`) in an ordinary pull
     request, its subject
     `revert: take back the vX.Y.Z release commit`. The tag job passes
     the revert over, and the revert removes the changelog section and
     the files the release commit added.
  2. The Release PR is regenerated from the default branch as the same
     version, its path derived against what is published now. Merge it
     as any other.

- **Tag-mint App dead**: break-glass in
  [`continuity.md`](continuity.md) — an org owner disables the tag
  ruleset, mints by hand, re-enables, records the event.

- **rekor-monitor: a certificate did not reconcile** (an issue titled
  `certificate at CT index N did not reconcile (<conditions>)`, one per
  certificate): `stele assert signer-certificates` found a certificate
  for the signer identity that it could not tie to a signing the org
  performed (#1250, #1339). It carries `red-check`, and a person closes
  it: no later run judges that certificate again (#3563). This is a
  stop-everything event: rotate nothing until you know how the identity
  was minted. The issue names each failed condition with stele's reason
  and every claim it read from the CT entry, including the run that
  asked for it. Open that run. If it is a real org signing, the failed
  condition is the defect: a caller workflow at an unmerged commit
  (`caller-branch`), a signer called outside the policy's callers
  (`direct`), or a reusable workflow outside them in a signing run
  (`foreign`). Fix that and record it on the issue. If the run does not
  exist, or is not the org's (`run`), or never called the signer at that
  digest (`signer-in-run`, `chain`), treat the identity as compromised:
  find the push to the signer repository that minted it (`signer-branch`
  names a commit off its default branch, or one no branch holds).
  Reconciled certificates are in the run's log, one line each.

- **red: the signer-identity watch is gaining on the log
  (signer-identity-watch)** (the `gaining` job's red-check issue,
  #1966; its finding is "the signer-identity watch is behind", #1967):
  stele reads Fulcio's certificate log from its checkpoint in up to
  fourteen sequential legs a run, and the run did not gain on the log
  (#1353, #1339). Gaining is counted in entries, from stele's own
  checkpoint: outstanding is its tree size minus `next`, the first
  index not yet judged. The finding names the next index, the tree
  head, the outstanding count when the run started and now, this
  run's outcome, and each reason a leg stopped with the number of legs
  that gave it (stele's `stopped` fact; "no report" for a leg that
  handed none on). A backlog alone is not this issue: a run whose
  outstanding count fell is gaining. What makes the job red: a run
  that did not advance the checkpoint (the log or the forge throttled
  through every leg, reads that did not complete, every leg killed
  before its save, stele refusing to start), and a run that advanced
  but ended with no fewer entries outstanding than it started with. A
  leg is red only for its own failure, never for judging nothing. A
  leg killed before its save persists nothing; the next leg judges
  the range again. A tree head that does not extend the checkpoint's
  is refused by name and the checkpoint is left as it was: that is the
  log misbehaving, not the watch. A run with no checkpoint refuses to
  start, by name; dispatch the workflow with `start-at` set to the
  next index the last saved checkpoint recorded (the gaining job
  prints the newest checkpoint's next index every run), never the
  log's head, which skips the unread range. `start-at` is refused
  while a checkpoint exists, and only the first leg is given it.

- **Never watched (recorded 2026-11-15, #1237)**: issuance to the
  signer identity before the certificate-log checkpoint was founded.
  The Rekor scan this replaced completed no run after 2026-10-18, so
  certificates issued from then until the founding run on `main` were
  never checked. The CT log is not back-filled (hundreds of millions of
  entries); the founding run's log prints the tree size it started at.

- **red: Rebuild the latest release at its own tag** (the red-check
  issue of a caller of `repro-latest.yml`, the job's name after its
  caller's; #3563, #3855): the scheduled reproducibility audit did not
  pass. The issue is the default branch's run's, and that run only
  starts the audit at the release's tag and waits for it. The run at the
  tag files no issue; the finding gives its address, and it holds what
  was judged. A finding that the release "cannot be rebuilt by its own
  workflow" has no such run: the tag holds no audit to start, and the
  next release is what clears it. One that the rebuild "could not be
  read to its end" is no verdict either: read the run at its address.

  In the run at the tag, the job "Same bytes, or say so loudly" names
  the release and the class. A finding there that it "could not be
  compared" is no verdict: read which step failed and start the audit at
  the tag again (#1262), with `gh workflow run <file> --ref <tag>`. For
  one that "did not rebuild to the published bytes", read the scope the
  finding states before you diagnose, because stele's two finding kinds
  mean different things. A digest that **differs** from the published
  one is a build input that escaped pinning, or a later runner image,
  and never a newer canon (#3855). An artifact reported **absent** is
  one the judged population held and that rebuild did not produce: the
  population is the one target the audit rebuilt, never the class's
  others (#637). Neither is consumer-facing (the published bytes are
  still the attested ones); diagnose a divergence before the next
  release. The next green run on the default branch closes the issue.

- **The supported release carries an advisory and main does not remedy
  it** (an issue of that title, labelled `red-check`): the scheduled
  security release found the supported release affected and declined to
  cut a new one, for the reason in the body. Bump the dependency on
  `main`, or record a decision in the canon's `security/vex/`. The next
  run that would release, or finds the supported release unaffected,
  closes it, whether or not a release is pending
  ([`release.md`](release.md), "A fixed main becomes a release").

- **`audit:source-vsa` red on a ledger fork** (a link's
  `ledgerPrev.noteSha256` matches no note that exists): since the
  `stele emit` cutover this defect class is structurally
  unrepresentable in fresh links — one shared digest, hashing the
  note read back from the object store, compare-and-swap append — so
  a fork now means the predecessor's note was rewritten after
  emission or the chain is presented out of order (stele's
  `chain-format.md`, the ledger). Do NOT delete-and-repush; read the
  archived history first (`refs/archive/notes-v2-2026-08-18`; the
  #434 record in `source-track.md` is the worked example of
  misdiagnosing this red). Never re-found the chain; a fork is bad
  links, not a broken history.

- **`startup_failure`, no jobs, no log**: a permissions elevation or an
  Actions-allowlist rejection. Check: does every `uses:` job restate its
  callee's permissions; is every action on the org allowlist (including
  actions used *inside* any third-party reusable).

## Verifying, as a consumer would

```bash
gh attestation verify <artifact> --owner monumental-archive \
  --signer-workflow monumental-archive/signer/.github/workflows/sign.yml \
  --signer-digest <signer-commit> --source-ref refs/tags/<tag> \
  --deny-self-hosted-runners
```

That recipe is for a human at a terminal, where `<signer-commit>` is
looked up fresh each time — from the `sign.yml@<sha>` `uses:` pin in the
tree that produced the release, the tree's one statement of the trusted
signer.
**In a workflow, never write the digest as a literal**: nothing bumps a
SHA inside a shell command, so it drifts from the `uses:` pin the
certificate will actually carry — the #314 failure, a literal frozen at
the signer's first commit while the `uses:` line was bumped twice, every
dispatch a guaranteed identity mismatch. Workflows use the
`verify-signed` action, which derives `--signer-digest` from the calling
workflow's own `sign.yml` pin at run time (`lint:signer-pin` reddens any
literal):

```yaml
- uses: monumental-archive/.github/.github/actions/verify-signed@<sha> # vX.Y.Z
  with:
    files: out/artifact-one out/artifact-two
    # bundle: path/to/bundle.jsonl   # offline mode, same identity pins
```

- The verification verdict (artifact VSA): **every class carries one,
  in the attestation store** — verdicts are rendered after the release
  publishes, and a published release is immutable, so the store is the
  VSA's only home (#209; releases cut before `.github@v1.13.0` instead
  carry `attestations-vsa-{crates,npm}.intoto.jsonl` as assets, two
  classes only). Fetch-then-filter, because GitHub's attestations API
  rejects the VSA predicate type as a query filter (`HTTP 422`, measured
  on `release-lab@v0.16.3`) even though the attestation is present. The
  rejection is type-specific, not a property of the endpoint: the same
  filter accepts `https://openvex.dev/ns/v0.2.0`, which is why the VEX
  recipe below needs no fetch-then-filter dance:

  ```bash
  gh api "repos/<owner>/<repo>/attestations/sha256:<digest>" \
    --jq '.attestations[].bundle' |
    jq -c 'select(.dsseEnvelope.payload | @base64d | fromjson
      | .predicateType == "https://slsa.dev/verification_summary/v1")' \
    > vsa.jsonl
  gh attestation verify <file-or-oci://ref@digest> --repo <owner>/<repo> \
    --signer-workflow monumental-archive/.github/.github/workflows/verify-release.yml \
    --predicate-type https://slsa.dev/verification_summary/v1 \
    --bundle vsa.jsonl
  ```

  **The verdict is the org's second root of trust (#264).** Provenance
  and producer evidence verify under the signer identity above; the
  verdict verifies under the VERIFIER's own —
  `monumental-archive/.github/.github/workflows/verify-release.yml`, the
  doubled `.github` correct as always. The workflow that computed the
  verdict is the certificate subject, so `verifier.id` is a tautology
  rather than a field taken on faith; pin `--signer-digest` to the canon
  release commit the publishing repo pinned. **Version boundary:**
  verdicts on releases cut before `.github@v1.14.0` were signed by the
  org signer instead — verify those with `--signer-workflow
  monumental-archive/signer/.github/workflows/sign.yml`, the recipe this
  one replaced (the same shape as the `attestations-vsa-*` asset caveat
  below, which applies to releases cut before `.github@v1.13.0`).

  **A release tag's source verdict** (#1350) is one signed statement
  binding the tag to its commit and to the source level that commit's
  chain link holds. It is published as the release asset
  `source-verdict.json` from `.github@v1.70.2` on. One command reads
  it, from a clone holding the branches, the ledger and the tag:

  ```bash
  git clone --bare https://github.com/<owner>/<repo>.git repo.git
  git -C repo.git fetch origin 'refs/notes/*:refs/notes/*'
  stele verify source-vsa --repo <owner>/<repo> --tag vX.Y.Z \
    --git-dir repo.git --machinery-digest <canon commit> \
    --policy policy.json
  ```

  It checks:

  - the signature, under the same verifier identity as the release
    verdict;
  - that the subject is the tag's commit, and that `sourceRefs` names
    exactly the tag;
  - that the claimed level is no higher than the commit's link shows
    today.

  The policy is the canon's own `slsa/policy.json` at the pinned
  commit.

  **Release tags are signed at the mint** (#349 S4): gitsign puts a
  keyless x509 signature in the tag object's PGP slot, under the same
  Sigstore root of trust as everything else. The limit, stated rather
  than discovered: `git verify-tag` succeeds for a verifier with
  gitsign configured (`gpg.format=x509`, `gpg.x509.program=gitsign`,
  identity pinned to the org's workflow SAN and the Actions OIDC
  issuer), not universally — plain gpg reports the signature as
  unverifiable, and GitHub's own UI shows these tags as unsigned
  because it cannot validate gitsign certificates. Tags minted before
  gitsign reached a repository are immutable and unsigned (the recorded
  residual in `source-assessment.md`); `audit:release-tags` judges every
  tag from its repository's start (`releasesFrom` in `slsa/policy.json`)
  on, and each one owes a signature.

  Gate on `verificationResult: PASSED` and `verifiedLevels` instead of
  re-deriving the policy yourself; a consumer who distrusts verdicts
  still has the provenance bundles in the release.

  **A verdict is falsifiable from its own evidence list.** The predicate
  carries `inputAttestations` — every bundle the verifier opened, by URI
  and sha256 — appended inside the loop that verified each one, so it
  cannot list what was not read. A consumer who wants the verdict
  checked rather than trusted fetches each entry, confirms it verifies
  under the signer and that its subjects cover the artifact in hand. A
  verdict asserting something untrue must either list evidence that
  fails those checks or list none at all; a verdict whose evidence
  checks out is one you could have derived yourself. Expect
  `resourceUri: pkg:github/<owner>/<repo>@v<version>` — the release the
  verdict covers; per the VSA spec, this stated expectation is the
  out-of-band channel, so a VSA naming any other resource must be
  rejected. `verifiedLevels` claims `SLSA_BUILD_LEVEL_3` and only that:
  one level, one track, exactly what the verdict's own loops verified.
  For image subjects the verdict's byte basis is content addressing
  itself; what the org verified is the tag→digest binding and the
  signed provenance at the index digest (`release.md`). Absent on
  dry-run releases, by design: a rehearsal must never sign "PASSED".

- The dependency triage verdict (VEX): **every decision in the canon's
  `security/vex/` is in the attestation store too**, signed on merge
  (`vex-attest.yml`) through the org's one signer over the digests of
  the releases the decision was derived to affect
  (`security/vex/README.md` has the keying rule):

  ```bash
  gh attestation verify release-lab-0.14.2.spdx.json \
    --repo monumental-archive/.github \
    --predicate-type https://openvex.dev/ns/v0.2.0 \
    --signer-workflow monumental-archive/signer/.github/workflows/sign.yml
  ```

  The measured run (#610, on the recovery dispatch that closed #596 —
  the serde_cbor decision over a real release-lab SBOM asset):

  ```text
  predicateType=https://openvex.dev/ns/v0.2.0 subjects=484
    signer=…/signer/.github/workflows/sign.yml@65007b2d596ea691d118584899bdacc28e1ce425
  ```

  **The subject is a published release asset, not the decision
  document.** The claim is bound to the digests of the releases the
  decision was DERIVED to affect, so you verify a file you already
  hold from a release, and the OpenVEX document arrives as the
  predicate. Attestations live on the canon repository — the
  decision's home — so `--repo monumental-archive/.github` even
  though the asset came from another repo's release. No
  fetch-then-filter here: the API accepts this predicate type as a
  server-side filter (the `HTTP 422` above is VSA-specific).

  **Run the negative control once, so a pass is not vacuous**: the
  same command against a file that is not a subject exits 1 with
  `HTTP 404` (measured on the same run) — a recipe nobody has watched
  fail is a recipe nobody has tested.

- **The two comparisons the CLI has no flag for.** `gh attestation
  verify` compares builder identity and canonical source repository, but
  exposes nothing for `buildType` or `externalParameters` — the other
  two of the four fields `verifying-artifacts` asks a verifier to
  compare. The org's release-path verification asserts both before any
  verdict is assembled (`verify-release.yml`, verdict mode). A consumer
  completing their own verification reads the statement out of the
  verify call's JSON and asserts on it — expected `<owner>/<repo>` and
  tag substituted:

  ```bash
  gh attestation verify <file> --repo <owner>/<repo> \
    --signer-workflow monumental-archive/signer/.github/workflows/sign.yml \
    --format json |
    jq -e '.[0].verificationResult.statement.predicate.buildDefinition
      | .buildType == "https://actions.github.io/buildtypes/workflow/v1"
        and (.externalParameters | keys - ["workflow", "inputs"] == [])
        and (.externalParameters.workflow
             | .repository == "https://github.com/<owner>/<repo>"
               and .ref == "refs/tags/<tag>"
               and .path == ".github/workflows/publish.yml")'
  ```

  The spec's own wording is to *reject* unrecognised
  `externalParameters` fields, which is what the `keys` subtraction
  does. The canon repository's entry workflow is `self-publish.yml`
  rather than `publish.yml`; everything else in the org uses the canon
  filename.

- Images: same command with `oci://<image>@<digest>` (the **index**
  digest — per-arch digests are not covered).

- Offline: add `--bundle attestations*.intoto.jsonl` from the release.

- GitHub's own binding: `gh release verify <tag>` /
  `gh release verify-asset <tag> <file>`.

- npm's independent provenance: `npm audit signatures` (names the
  caller's workflow, not the signer — two paths, both documented).

- Checksums without tooling: `sha256sum -c checksums.txt`.

### The whole release in one command, and how to name an image subject

`gh attestation verify` answers "is this artifact attested". `stele
verify release` answers the release-shaped question — every subject, its
provenance, the release decision and the planned inventories, under the
committed policy:

```bash
gh release download <tag> --repo <owner>/<repo>
grep -E '\.spdx\.json$' checksums.txt > sboms.sha256   # decision candidates
stele verify release --policy <canon-checkout>/slsa/policy.json \
  --repo <owner>/<repo> --tag <tag> \
  --subjects subjects.sha256 --sboms sboms.sha256 \
  --inventories inventories.sha256 \
  --signer-digest <signer-commit> --machinery-digest <canon-commit>
```

`--subjects` is a sha256sum manifest, and **an image subject goes in it
like any other line** — the index digest, two spaces, the image
reference, no `sha256:` prefix and no tag:

```text
e751d510a2b45806ab03ce41794b44cee5b5eb8fd078452530dc23a65a77edd5  ghcr.io/monumental-archive/iiif-server
```

That is the one thing this recipe could not previously tell you (#809).
A release that ships only an image has **no file subjects at all**, and
handing the verb an empty manifest earns `verify: no subjects — an empty
proof is not a proof` — a correct refusal of a bad input that reads like
an unverifiable release. Resolving the tag to that digest is the
consumer's own step, and it is half the point: the publish path proves
the tag serves the attested index, and a stranger repeats it rather than
trusting it. Anonymously, no docker daemon:

```bash
TOK=$(curl -s "https://ghcr.io/token?scope=repository:<owner>/<repo>:pull" | jq -r .token)
curl -sI -H "Authorization: Bearer ${TOK}" \
     -H "Accept: application/vnd.oci.image.index.v1+json" \
     "https://ghcr.io/v2/<owner>/<repo>/manifests/<version>" |
  awk -F': ' 'tolower($1)=="docker-content-digest"{print $2}'
```

Measured on iiif-server v0.2.2, the org's first oci-image-only release
(#671, #775), with stele v0.33.0:

```text
verify: v0.2.2 is commit c1ff101112b593aea495857647744a018aae2e18
verify: provenance b318fe16c6c0 verified (via ghcr.io/monumental-archive/iiif-server)
verify: release decision verified: OPEN for v0.2.2 over 1 planned inventory document(s)
verify: release monumental-archive/iiif-server@v0.2.2: source revision c1ff101112b593aea495857647744a018aae2e18,
        2 attestation(s) opened over 1 subject(s), the subjects --subjects names
```

exit 0. **Negative control, as everywhere else here** — one hex digit
changed in the subject digest: `no attestation retrievable … HTTP 404`,
exit 1. A recipe nobody has watched fail is a recipe nobody has tested.

## Canon changes (this repository)

A shared workflow's permissions and inputs are a public contract; adding
a permission breaks every caller as `startup_failure`. The gate and
the canon's own release prove most changes; `release-lab` is where a
change specific to a class the canon does not ship is tried, and it
is not a gate on any other repository's pin (MAINTENANCE.md). Stub
pins in `workflow-templates/` advance together to one SHA after merges.
The lab's cycles are cheap by design: version numbers there are spent
freely — a red run costs a patch number, never a consumer.

The canon's cycles are cheap the same way. A change to `release.yml`,
`publish.yml`, `verify-release.yml` or `release/*` runs first in the
canon's own release and cannot be rehearsed anywhere else: consumers may
not pin an untagged canon SHA (`lint:canon-pins`), publish refuses any
ref that is not a `v*` tag, and `self-publish.yml` requests no
`dry-run`. Cut it and watch. `self-publish.yml` ships one class
(`source-archive`) in minutes, so a red canon release costs a version
number and no consumer — spend them as freely as lab patch numbers
(`.github@v1.24.0` published with its verdict leg red;
`.github@v1.24.1` fixed it, #367). The canon proves the machinery runs;
the lab, publishing four classes at every Postgres major
`docker/pgrx-base-images.toml` maps, proves it works.

Each scheduled workflow (`slsa.yml`, `org-settings.yml`,
`pins-and-belt.yml`, `badges.yml` and the `repo-*.yml` subjects) runs
one at a time, and the forge holds a single pending run behind it: a
second dispatch while one waits cancels the waiting one with no job
run (three were lost that way on 2026-11-19 — issue 1617). That is
deliberate — it bounds the API budget a run spends — so when one is
already running or pending, read that run
(`gh run list --workflow <file> --repo <repo>`) instead of dispatching
again. The forge's `queue: max` would keep every pending dispatch, and
these workflows do not take it: a replaced audit loses nothing, since the
run that replaces it reads the same org, and each run spends the audit
App's budget. The release workflows do take it (issue 3538).
