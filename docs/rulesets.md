# Org rulesets

The org's branch and tag rules, applied **org-level** in the GitHub UI,
`enforcement: active`, scoped `~ALL` — which is dynamic, so repositories
transferring in later are covered with no further step.

The UI is the enforcement *and* the source of truth. This document is the
record of what is configured and why. There is deliberately no JSON mirror
and no apply script: three rulesets across one org is a settings screen,
not infrastructure. Keep this document true when a ruleset changes — and
note that weakening a rule is a SLSA **continuity-resetting event** for
every source-track claim that names it (see `slsa-reference.md`), so a
ruleset edit is never routine.

## The three rulesets

**`org-default-branch`** — every repo's default branch:

- block deletion, block force push (`non_fast_forward`)
- required linear history
- required signatures
- required status check `ci / ci`, strict (branch must be current),
  bound to GitHub Actions (`integration_id: 15368`). The binding is
  what the source level reads: without it any app could report a check
  of that name, `ORG_SOURCE_GATED` is not live and every push is
  attested at L2. It was lost on 2026-08-24 when the rule was removed
  and re-added in the UI, whose source picker does not offer GitHub
  Actions for an org ruleset, and restored through the API on
  2026-11-14 (#1141). Re-adding this rule in the UI drops it again.
- pull request required; stale reviews dismissed on push; review threads
  must be resolved; allowed merge method `squash` only
- `bypass_actors` empty

**`org-default-tag`** — all tags, every repo: no creation-time lock, but
block update, move and deletion. Tags are immutable once created.

**`org-release-tag`** — `v*` tags, every repo: creation restricted; sole
bypass actor is the tag-minting App (`monumental-archive-tag-mint`, App id
6436842, `Integration`, installed org-wide).

## The four Apps

Each of the org's own Apps is lent to the jobs that need what it holds,
and to no other (#3543). All are installed on every repository, and only
the first is a bypass actor of any ruleset.

| App | Does | Holds | Credential |
| --- | --- | --- | --- |
| `monumental-archive-tag-mint` | pushes the release tag | Contents: write | none: trust policies |
| `monumental-archive-audit` | the audits' reads | read-only grants | none: trust policies (#3559) |
| `monumental-archive-release` | Release PRs, burn records, release evidence, security-release merges | Contents and Pull requests: write | `RELEASE_APP_PRIVATE_KEY`, org secret |
| `monumental-archive-propose` | proposal commits and pull requests | Contents and Pull requests: write | `PROPOSE_APP_PRIVATE_KEY`, org secret |

**A trust policy stands where a key did.** GitHub's workload federation
lets an App answer a workflow's own identity: a policy names one
repository, one workflow file, one branch and its events, and is matched
on the file that started the run, never on a shared workflow it calls. On
the tag-mint App there is one for each repository that releases, named
`<repository>-release`: its release workflow, `main`, `push` and
`workflow_dispatch`. On the audit App there is one for each of the
canon's workflows that mints its token, on `main`, for the events the
file declares: `audit-slsa`, `audit-org-settings`, `audit-level-assert`,
`audit-rekor-monitor` and `audit-vex-attest`. An App holds ten policies
at most, GitHub's limit; each of the two uses five.

**The release and propose keys are org secrets**, so a workflow on any
branch of any repository can read them. With the release key it could
change a draft release or merge a Release PR; it cannot create a `v*`
tag, because neither App is a bypass actor. The two hold the same grants
and are two so that a Release PR and a proposal each carry the name of
what made them.

## Environments

An environment with no branch policy serves its secrets to any branch
that names it, so each states the refs it admits:
[`settings/environments.json`](../settings/environments.json) holds them,
`belt repo-baseline apply` writes them, and `check` reports one that
admits other refs or that the file does not name. GitHub creates an
environment, with no policy, for the first job that names one.

## A ruleset lands with its enabler, never before it

The `v*` creation lock's enabler is the minting App, which exists and is
the sole bypass actor — both halves proven (below), so it runs `active`.

The branch ruleset's enabler is the shared gate: `required_status_checks`
naming a context a repository never reports leaves its pull requests at
*"Expected — waiting for status to be reported"* forever. The fix is
always to adopt the gate in that repository, never to soften the rule.

The trap there: a repo can run perfectly good CI and still fail, because
the **check name is the contract**. A repo can lint harder than the shared
gate does and still never report `ci / ci`, which leaves its pull requests
waiting forever. A repository that transfers in must adopt the gate
*before* it can merge anything — the intended order, not a hazard.

## Why these rules and not more

Scored against OpenSSF Scorecard's `Branch-Protection` check, whose tiers
and weights are in `checks/evaluation/branch_protection.go`:

| Tier | Points | Requires |
| --- | --- | --- |
| 1 | 3 | block deletion + block force push |
| 2 | 3 | required approving reviews ≥ 1 **and** up-to-date branches + last-push approval + PRs required to change code |
| 3 | 2 | required status checks |
| 4 | 1 | `minReviews = 2` **and** code-owner review |
| 5 | 1 | dismiss stale reviews **and** protection applies to admins |

**The tiers are sequentially gated, and this is the part that matters.**
`computeFinalScore` adds a tier's points and then *returns early* if that
tier was not scored at its maximum:

```go
score += normalizeScore(basicScore, maxBasicScore, basicLevel)
if basicScore < maxBasicScore { return int(score), nil }
score += normalizeScore(adminNonAdminReviewScore, …)
if adminNonAdminReviewScore < … { return int(score), nil }
score += normalizeScore(contextScore, …)   // never reached unless tier 2 maxed
```

So a tier cannot be claimed out of order. Required status checks are tier
3 and score **nothing** while tier 2 is unmet, no matter how strictly they
are configured.

Tier 2 needs `required_approving_review_count > 0`, and GitHub will not
let you approve your own pull request. So for a solo maintainer the check
stops after tier 1: **3/10, and no configuration changes that.** Being an
organisation does not change it either — org-level application is
governance rather than score.

**Everything above tier 1 is therefore configured for its own sake, not
for points**, and that is the right reason: required status checks, linear
history, required signatures and an empty bypass list each prevent a real
failure. The badge effort belongs on the other nineteen checks, which are
not gated and where sixteen can reach 10/10.

Revisit the moment a second maintainer exists: tiers 2, 3 and 4 unlock
together and are worth six points, not four.

## Deliberate choices

**`bypass_actors` is empty on the branch ruleset, deliberately.**
Scorecard's `branchProtectionAppliesToAdmins` probe checks exactly this,
and an exemption for yourself is the common way to score zero on it while
believing the branch is protected. `current_user_can_bypass: "never"` —
the org owner is bound too.

**The merge method is `squash` only**: `required_linear_history` blocks
merge commits anyway, and `rebase` went when the Source track stood up —
squash-only is what makes "every revision reachable from a protected
branch was approved" claimable as an `ORG_SOURCE_` property (decided
under #120, enforced since 2026-08-10; continuity-ledger Boundary B is
defined by this narrowing).

**A repository carries one ruleset of its own, and only that one: the
merge queue.** The three above are the enforcement, org-level and
`~ALL`, so any other repo-level ruleset can only be redundant with them
or contradict them — and the contradiction is not theoretical:
iiif-server arrived with `protect-main`, whose five required contexts
named the pipeline its import was deleting, and its first PR sat blocked
with every org rule satisfied (#671). Rulesets are a different API
object from classic branch protection and both survive a transfer, so
`belt repo-baseline check` reports each of them per repo and
deletes neither: quietly changing a repository's merge rules from a
script is the wrong kind of helpful (#761, #876).

## The merge queue

`strict_required_status_checks_policy` means a pull request must be
current with the default branch to merge, and every merge puts every
other open pull request behind again. Neither of GitHub's update
buttons survives the gate — one adds a `Merge branch …` commit
`lint:commits` refuses, the other rebases server-side into an unsigned
commit `required_signatures` blocks — so the only route was a local
rebase and force-push per pull request, per merge.

The queue removes the step rather than easing it. A queued pull request
is squashed onto the real tip of the default branch in a temporary
`gh-readonly-queue/…` branch, the gate runs there, and it merges if
that passes. "Behind" stops being a state. Proven on this repository,
2026-11-13: #1117 was the first entry; #1107 and #1112 then merged
while behind; Renovate's #1118 and #1119 went through with nobody
touching them. The queue's squash commit passes `lint:commits` and
`lint:dco` and lands verified.

**It is the one rule that cannot be org-level.** GitHub does not offer
"Require merge queue" to an organisation ruleset, so the org-wide
statement is made the way the other per-repo settings are:
[`settings/merge-queue.json`](../settings/merge-queue.json) is the
ruleset, `belt repo-baseline apply` creates or corrects it in
every repository the queue is available to, and `check` reports a
repository that lacks it or has changed it. Squash, groups of one to
five, a 30-minute check timeout, the same as the gate job's own limit
(`ci.yml`, `timeout-minutes`). The timeout covers the whole run, not one
job, and a run that outlasts it is dropped however close it is: at 15
minutes the queue dropped a pull request 27 seconds before its gate
passed. A repository may run its gate on fewer runners and wait longer
for it, so the timeout is there for a hung run, not a slow one.

**The gate must run on the queue's branch**, so every gate stub carries
a `merge_group` trigger; it is in the master every repository's stub is
written from, and `lint:canon-files` holds the stub to it, queue or not,
so the trigger is always in place before the ruleset arrives.

**`branch_protection_failure` after a green merge-group run is a bad
signature.** The queue removes the pull request with that reason and
nothing else. Read the group commit's signature at once — GraphQL
`pullRequest { mergeQueueEntry { headCommit { oid } } }` right after
queueing, then `gh api repos/<repo>/git/commits/<oid> --jq
.verification` — and if it says `verified: false`, the PR body is the
cause: shorten or reword it and re-queue. The one cause measured is a
body line that begins with `committer`: GitHub writes its `gpgsig`
header after that line, inside the message, so the signature no longer
matches the commit it is stored in (#1529). The gate's squash-message
step refuses such a body by line number, so it should not reach the
queue.

**A repository carries the queue exactly when GitHub offers it one**
(#2140): when it is public, or when the org's plan is Enterprise Cloud.
The org has been on Enterprise Cloud since 2026-11-26
(`gh api orgs/<org> --jq .plan.name` reads it), so the private
`monumental-archive` carries the same ruleset as every public
repository. One predicate decides both modes, and its inputs are read
every run, never assumed: the repository's visibility, and the org's
plan (`orgs/<org>` → `.plan.name`, served to owners only, read once at
the first repository that is not public). `apply` creates or corrects
the ruleset wherever the queue is offered and leaves it alone
elsewhere; with the plan unreadable a private repository gets its
settings and nothing is written to its queue. `check` reports a
repository that is offered the queue and lacks it, and with the plan
unreadable every private repository is drift, never passed over.

**A lapsed plan is its own finding.** A private repository that still
carries the queue on any plan but Enterprise Cloud has pull requests
that cannot merge, because the ruleset requires a queue GitHub no
longer runs for it. `check` says so by name — the repository, its
visibility and the plan — and the fix is to delete the ruleset in
Settings → Rules. That is the one way this goes wrong silently, so it
is guarded rather than assumed away.

**`required_signatures` and the tag rules earn no Scorecard points** —
there is no probe for either. They are here because the attestation chain
depends on them: provenance names a tagged commit, and a movable tag
breaks every signature that references it.

## The release-tag lock (proven, and live)

`v*` tag creation is restricted so release tags cannot exist except via
the pipeline (`release.md`). Activation had a hard order, since doing it
early locks releasing out entirely, and every step is done, 2026-08-09:

- **Negative**: a human pushing `v9.9.9-negative-test` is rejected —
  `GH013 ... Cannot create ref due to creations being restricted.`
- **Positive**: merging a release PR mints an annotated tag and a draft
  release through the App's bypass.
- Applied org-wide at `active`, alongside a phase-2 pipeline proven end
  to end in the lab.

**`evaluate` mode proves neither half.** It enforces nothing, so a human
push is not rejected; and a bypass actor records no evaluation, so the
App's bypass leaves no evidence either — the rule-suites log stays empty
and looks indistinguishable from a working lock. Prove the rule at
`active` on a throwaway repository, never at `evaluate`.

Break-glass for a dead App is an org admin disabling the release-tag
ruleset — record the change here, don't click and forget.
