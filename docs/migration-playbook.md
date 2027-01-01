# Repo migration playbook

The ordered runbook for moving a repository into the organisation's
governance. Authored with the full standup context; executed per-repo in
a fresh session **started in the target repo's checkout**.

## Session preamble (read to the session, verbatim)

> The `monumental-archive/.github` repository's documentation is the only
> authority: its CLAUDE.md, this playbook, `scaffold/README.md`, and the
> toolbelt. This repository's existing CLAUDE.md, configs, CI, and any
> prior session's decisions are **inputs to be judged, not followed**.
> Read every relevant doc end to end before acting on it. Nothing is
> migrated by copy; everything is re-derived against the canon.

## Prerequisites (once, before any migration)

- [ ] Release pass complete (`.github#28`): this repo has tags, the
      lefthook remote and workflow template pin versions, the `v*` tag
      ruleset and tag-mint App exist.
- [ ] **Identify the repo's version source** against the phase-1 contract
      (docs/release.md, "The version source"): Cargo workspace, tags-only,
      or an unbuilt branch (package.json, single-crate Cargo, …). An
      unbuilt branch is a named prerequisite to stand up in `release/`
      first — not a release-day surprise; phase 1 fails only at release
      time, the one time it runs.
- [ ] **Org-wide tooling survey** (its own session): inventory every
      tool, config, and CI job across all candidate repos. Verdict each:
      **belt** (docs-first standup here, org-wide), **repo-specific**
      (stays, e.g. pgrx), or **retire** (duplicates a belt tool —
      e.g. codespell vs typos, markdownlint vs rumdl, taskfile vs mise).
      Migrations execute against a settled belt.

## Phase 1 — transfer and settings (owner, ~minutes)

- [ ] Transfer the repo into `monumental-archive`.
- [ ] Attach the org security configuration of the repo's visibility
      (transfers do **not** inherit the new-repo default): Settings →
      Advanced Security, or the API attach call in `security/README.md`.
- [ ] `mise run belt -- repo-baseline apply`
      (from the `.github` checkout — settings, labels, immutable OIDC
      sub claim, the refs each environment admits, the `publish`
      environment where the canonical entry `publish.yml` exists, and
      the `merge-queue` ruleset on a public repository). The gate stub's
      `merge_group` trigger must be on the default branch first, or a
      queued pull request waits for a check that cannot report.
- [ ] The ORG's rulesets need nothing: they are org-level,
      `enforcement: active`, scope `~ALL` — a transferred repo is covered
      the moment it lands. **The repo's OWN rulesets are a different
      matter**: they survive the transfer and the org-level sweep does
      not touch them, so delete them in Settings → Rules. This is the
      one that blocked iiif-server — `protect-main` required five
      contexts from the pipeline the import was deleting (#671, #876).
      `belt repo-baseline check` reports any that survive, and never
      deletes one. The single exception is `merge-queue`, which `apply`
      writes (`rulesets.md`).
- [ ] **Delete the repo's CLASSIC branch protection** (Settings →
      Branches). It survives the transfer, it is a different API object
      from the rulesets so the sweep above does not touch it, and its
      required contexts name the pipeline you are about to delete:
      iiif-server arrived requiring five, and its first PR sat blocked
      on "5 of 5 required status checks are expected" with nothing able
      to report them (#761). Rulesets are the law; classic protection is
      redundant with them or contradicts them. `belt repo-baseline check`
      reports it and never deletes it — this is the hand step.
- [ ] Org secrets and App installations need nothing either: every org
      secret is readable by all org repositories and every App
      installation is all-repositories,
      so an arriving repo is granted them by arriving. Verify only if
      the baseline audit reports drift — `audit:baseline-drift` reds on
      an installation that is not all-repositories. The retired
      alternative is why this line exists: under the old per-repo
      selection, tag-mint was on nobody's checklist, and the first
      import to reach a release died on an unreadable 404 (#757, #751).
- [ ] A repository that releases gets its trust policy on the tag-mint
      App before its first release (`MAINTENANCE.md`, "A repository
      starts releasing").
- [ ] Verify: `belt repo-baseline check`, started the same way, exits
      clean; ruleset shows `current_user_can_bypass: never`.

## Phase 2 — scaffold and toolchain (session, in-repo)

- [ ] Do NOT copy a config the belt delivers. Anything only a belt tool
      reads — clippy, rustfmt, arbitre, typos — is passed to the tool from
      the canon at run time, so a repo carries no copy
      to drift and gets the current one at its pinned SHA (#445). The
      stubs below are the files something OUTSIDE the belt reads: editors
      (`.editorconfig`), GitHub (`renovate.json`), the release scripts, or
      what is the repo's own: its identity (licences, `REUSE.toml`) and the
      lists of its dependency tree (`deny.toml`). A `deny.toml` that states
      a setting is refused: the policy is the canon's
      `mise/deny-org.toml` (#3861).

- [ ] **The deletion rides the pin bump** (#620). A delivered config may
      only replace a repo-local copy once the consumer's pinned reference
      names a release whose belt actually reads the delivered one — the
      deletion lands IN that pin-bump commit, never before it. This is the
      pin rule the mechanism template already states for policy edits,
      applied to the surface it demonstrably also governs: delete first
      and the repo answers to neither config, because the tool falls back
      to its own defaults and nothing says so.

      Worked example, measured 2026-08-20: #608 deleted the canon's
      repo-local `committed.toml` and rerouted the `commit-msg` hook to
      `mise run commits:check`, but the reroute reaches a repo only
      through `lefthook.yml`'s remote `ref:`, and the pinned ref predated
      it — so the cached hook ran bare `committed`, found no config, and
      enforced committed's built-in defaults: `Banana(belt): add a thing`
      and `Fixes the belt tasks` PASSED while `fix(belt): …` was
      REJECTED. Scope enforcement was NOT lost (`Fix(nosuchscope):`
      passes either way, measured) — the loss is the type, format and
      wrap-aware 72-column rules. `pre-push` and CI bound it: nothing
      non-conformant reached `main`, but feedback was wrong exactly where
      it is cheapest.

      **Renovate bumps `lefthook.yml`'s ref one release LATER than the
      rest of the first-party group** — consistent across six historical
      bumps — so this window is longer than one release cycle, not one
      bot poll. While in it: verify with `mise run commits:check` and
      commit with `LEFTHOOK_EXCLUDE=committed`.

- [ ] Write the canon's files with `mise run fix`, from a
      `.github/canon.toml` that names the default branch and each
      workflow the repo runs (`docs/runbook.md`, "Wiring in a
      repository", step 1); in a `mise.toml`, a `mise.<env>.toml` or an
      `.editorconfig` the repo already has, put the marker line `fix`
      prints below the canon's lines and above the repo's own (#3860). A
      `renovate.json` the repo already has stays its own, and has to
      extend the org's preset (#3884); a rule in it that is true of a
      kind of repository goes in the preset. Copy the `scaffold/` stubs
      that are the repo's own per `scaffold/README.md`
      (CITATION/REUSE/badge-block where the runbook's wiring section
      says so — CITATION.cff is rendered by `fix:citation` from
      REUSE.toml, never copied filled); fill the repo-specific holes
      (real tools below the marker of each `mise.<env>.toml`, tasks in
      `mise-tasks/`, plus `ORG_COMMIT_SCOPES` in `mise.toml` if the repo
      restricts commit scopes; once that is on the default branch, run
      `repo-baseline apply` again, as each scope becomes an `area:`
      label). The belt allows `deps` and `canon`, the scopes the canon
      writes, itself, so a list need not name them.

- [ ] **Scorecard preflight** (the policy #83 executes against,
      formerly #88's ledger): run
      `scorecard --repo=github.com/<owner>/<repo>` locally before AND
      after transfer — no repo transfers below the documented ceiling
      (structural caps recorded there: Packaging −1, Pinned-Deps
      dented by the `$/` self-reference, `Maintained` time-capped for
      90 days) — and record the measured score as the repo's row in
      `security/scorecard-floors.txt`. Not optional diligence: the
      first `fix:badges` render adds the Scorecard shield, and the
      Monday audit fails an unfloored shield, so a skipped preflight
      is a red cron, not a quiet gap.

- [ ] **Pick and land the licence** (#214): `LICENSE` at the root,
      `LICENSES/<SPDX-ID>.txt`, the expression in `REUSE.toml`. The
      choice is per-repo (Rust convention `MIT OR Apache-2.0`; the
      canon is 0BSD). `lint:licence` reddens the gate until this is
      done, so a repo cannot be brought into conformance without it.

- [ ] **Keep the footing it takes contributions on** (#3906). The
      sign-off alone is the default. A repo that took them under a
      contributor agreement, as one under a copyleft licence may have to,
      keeps the agreement and its record of who accepted
      (`docs/runbook.md`, "Taking contributions under an agreement").

- [ ] Convert the existing task runner to mise tasks: every Taskfile (or
      Makefile/script) target becomes a task or is deliberately dropped,
      with the mapping recorded in the migration PR body. Repo-specific
      lint tools enter as `lint:*` tasks (auto-collected into `ci`);
      write-mode ones as `fix:*`; network-bound ones as `audit:*`.

- [ ] Delete tooling the survey retired. A repo carries no config for
      any belt tool unless it genuinely diverges — divergence is a
      documented exception, not a preference.

- [ ] **If the repo fuzzes** (a tracked `fuzz/`, as edtf and iiif-server
      already have), declare the dated nightly beside the stable pin, in
      the two-entry form `scaffold/mise.rust.toml` shows, and name it in
      `FUZZ_TOOLCHAIN` in `[env]` (#445). AddressSanitizer is
      cargo-fuzz's default and needs `-Zsanitizer`, so `audit:fuzz`
      refuses to run without it rather than quietly fuzzing unsanitized.
      The gate is unaffected: `lint:fuzz-build` compiles the targets on
      stable. What to fuzz is the repo's call and nobody else's — the
      belt enforces how fuzzing runs, never which functions deserve a
      target, the same division as `coverage:check` and its floor.

- [ ] **If the repo is Go, there is nothing to declare** (#445). The
      fuzzing engine ships in the toolchain, so no nightly, no sanitizer
      flag and no extra pin: `go.mod` is the whole setup. Any
      `func FuzzXxx(*testing.F)` is found by the belt on its own —
      `lint:go-fuzz-seeds` replays its seed corpus in the gate under the
      race detector, and `audit:go-fuzz` fuzzes it in the deep tests,
      twice per target (plain, then race). `lint:go-tidy` needs nothing
      declared either. Same division as above: the belt enforces how
      fuzzing runs, the repo decides what deserves a target.

- [ ] The once-per-clone lines of `CONTRIBUTING.md`, requirement 1.
      What the `pre-push` hook gates is the working tree at `HEAD`,
      on every push (#1281): `mise run ci`, an inline job in the
      canon's `lefthook/org-hooks.yml` that lefthook does not skip when
      the push changes no file. It executes nothing from lefthook's
      remote cache, which every worktree of the repository shares and
      which holds one canon ref at a time (#1426), so worktrees pinned
      to different canon refs can push side by side. It gates `HEAD`,
      not the ref being pushed, so a branch pushed from a checkout
      sitting on another commit is gated on the wrong tree; push from
      the checkout (or worktree) whose `HEAD` is the branch.

## Phase 3 — make the gate green (session, in-repo)

- [ ] `mise run ci` — fix everything it finds. Belt linters run at max;
      the repo conforms to the tools, never the reverse. Repo-specific
      exceptions are added only where a finding is genuinely wrong, each
      with a comment. A repo's own `_typos.toml` still works for domain
      jargon — typos merges it with the org vocabulary the belt passes.
- [ ] SHA-pin every `uses:` in existing workflows (the org requires
      full-SHA pins; unpinned workflows fail at startup).
- [ ] Delete the repo's CI workflow: the gate stub `mise run fix`
      wrote, `.github/workflows/ci.yml`, replaces it. Runner-level
      needs (matrix, cache actions, service containers) are the **only**
      justification for extra workflow YAML — if claimed, verify the
      need is real, then design it so jobs still only run
      `mise run <task>`.

## Phase 4 — verify and close (session + owner)

- [ ] PR through the gate; confirm the cloud `ci / ci` check passes and
      is required.
- [ ] Rewrite the repo's CLAUDE.md/README to describe the post-migration
      world (greenfield voice; no stale runner or tooling references).
- [ ] Confirm Renovate opened or adopted the repo (dashboard issue
      appears; `renovate.json` stub recognised).
- [ ] Old artefacts: archive superseded repos (e.g. the personal-account
      original, `renovate-config` once its last consumer moves).
- [ ] Run `mise run audit:links` and the drift check once more, org-wide.

## Known landmines (learned the hard way, 2026-08-09)

- Task shell lives in files (#2189). A repository's task is an
  executable file in `mise-tasks/` (mise's own task directory), or one
  a `[tasks.<name>]` stanza names with `file =`; lint:task-shell reds a
  `run` that holds shell. A file runs on its shebang, so each opens
  this way, and lint:task-shell reds one that does not (#3114):

      #!/usr/bin/env bash
      set -euo pipefail

  and no `[task_config] shell` is pinned anywhere: delete the line
  when converting. Ubuntu's `sh` is dash, and what goes wrong without
  the opening is worth knowing, because the loud half is not the
  dangerous half: `[[ ]]` and `<<<` fail outright, but a pipeline
  without pipefail lets a failing tool inside it pass the check.

- `pull_request` CI sits on a synthetic merge commit; `lint:commits`
  already handles it. Do not "fix" ranges per-repo.

- Tool walkers find lefthook's remote cache inside `.git/`; belt tasks
  read the tracked files git lists, NUL-separated (#1986).
  Repo-added lint tasks must do the same.

- Fine-grained PATs are REST-only, and Administration needs read+write
  to see merge-settings fields.

- Transferred repos inherit **nothing** automatically: not the security
  configuration, not baseline settings (org rulesets are the exception —
  scope `~ALL` covers arrivals). Phase 1 is not optional.

- **Transfer flips the OIDC subject claim** (post-2026-07-15 rule) to the
  id-embedding `repo:owner@id/name@id:` format. Everything keyed on
  identity changes at that moment: registry trusted-publisher matches,
  `ghcr.io/<owner>/*` paths, attestation identities — and attestations do
  not survive the transfer. Preview the future claim via GitHub's
  endpoint and confirm registry configs against it BEFORE transferring;
  re-verify a publish in the lab pattern after. **No production repo cuts
  a real release before its transfer** (canon, release.md). The lab's own
  rename is the rehearsal for this flip and goes first.

## The belt does not name the org (#579)

The universal belt expresses org identity in data, never in its own
text — swept and measured at #579. The criterion, decided there: does
a task's correctness depend on the literal, or merely on its scope?

- **Scope** comes from the environment: every org walk reads
  `${GITHUB_REPOSITORY_OWNER}` — one spelling, set by Actions, exported
  by hand for a local audit run. An unset owner is a named refusal,
  never a quieter walk.
- **Literals under test** — the canon's own coordinates, the trusted
  signer workflow ref, the shield endpoints — live in one canon-owned
  declaration, `security/identity.toml`, read through the one reader,
  belt/identity.py, in the tree the belt's package sits in. An adopter
  states their facts there instead of grepping the tasks.

The claim is measured, not asserted:
`grep -c monumental-archive mise/include/base.toml` is **1**, and every
remaining line is prose citing this org's history or the mise tool pin
for stele, whose TOML `[tools]` key is a source coordinate no
declaration can reach (inline by decision, reason at the pin).
