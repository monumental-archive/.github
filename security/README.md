# Org security configuration, as code

The canonical org security configurations — the one class of repo settings
GitHub lets an org centrally **enforce**: with `"enforcement": "enforced"`,
repo admins cannot change any feature the configuration sets.

There are **two shapes**, because visibility changes what the features
cost:

| record | for | Secret Protection + Code Security |
| --- | --- | --- |
| `org-default.json` | public repos | enabled (free on public) |
| `org-private.json` | private repos | disabled (metered on private) |

Nothing applies these files; they are the reviewable source of truth,
and `audit:security-config` holds them to what is live every Monday
(#1213), judging both shapes one way (#2223). For each, it derives
the configuration the record describes — the org's default for new
repositories of its visibility (`public` for `org-default.json`,
`private_and_internal` for `org-private.json`), never a recorded id —
and compares both ways: a record field that differs is red, and so is
a live field the record does not state, except the server's own (`id`,
`url`, `html_url`, `created_at`, `updated_at`, `target_type`) and
`name`/`description`. A default of `all` is red. Every roster member
must be attached to its visibility's configuration and `enforced`;
attached to the other shape's is red. A read the token cannot make is
CANNOT_JUDGE: the audit App needs Administration: read on the
organisation. Apply the public shape:

```bash
gh api -X POST orgs/monumental-archive/code-security/configurations --input security/org-default.json
```

Then (using the returned `id`) make it the default for new public repos
and attach it to every public repo that already exists:

```bash
gh api -X PUT \
  "orgs/monumental-archive/code-security/configurations/<id>/defaults" \
  -f default_for_new_repos=public
```

```bash
gh api -X POST \
  "orgs/monumental-archive/code-security/configurations/<id>/attach" \
  -f scope=public
```

The private shape the same way, from `org-private.json`, with
`default_for_new_repos=private_and_internal` and
`scope=private_or_internal`.

## The visibility rule

**A private repo never takes the `org-default` shape.** Secret Protection
and Code Security are metered products: on a private repository they do
not "fail to attach", they attach and bill, at $19 and $30 per 90-day
active committer per month. Measured 2026-08-21 on the org's first
private member (`monumental-archive`, imported under #672): applying the
default shape enabled both (`code_security: enabled`,
`secret_scanning: enabled`, CodeQL default setup configured 14:26Z), and
the meter read 0 only because it lags the first push. The org's decision
(Carl, 2026-08-21) is **no spend on private members**; the everything-on
shape for private repos was considered and rejected the same day.

Both shapes are live configurations, each the default for new
repositories of its own visibility: `org-default.json` for `public`,
`org-private.json` for `private_and_internal`. Neither is the default
for `all`, which would hand a newly created private repository the
public shape, which bills. A newly **transferred** repository takes
no default at all. So the import runbook step is: **transfer, then
attach the private configuration BEFORE the first push.** Enforced, the
attachment cannot be clicked back to enabled by a repository admin.

## Attaching over advanced CodeQL setup refuses

The org configuration attach reports **`failed`** on any repo carrying a
CodeQL *advanced-setup* workflow (measured on `iiif-server` and on
`monumental-archive-db` before conformance): default setup refuses to
enable over advanced setup. This is a known condition, not a fault — the
conformance PR's deletion of the repo's `codeql.yml` clears it, and the
attach then succeeds on a re-run.

## The Actions allowlist

Which third-party code may execute in org CI — org-level, Settings →
Actions → General → *Allow select actions*:

- **GitHub-owned allowed** (`actions/*`, `github/*`).
- **Marketplace-verified NOT allowed.** A verification badge is a
  publisher identity check, not a supply-chain one, and it is not ours to
  revoke — the set it admits changes without our review.
- **Patterns:** `monumental-archive/*` (our own), `jdx/mise-action@*`
  (the belt installer), `codecov/codecov-action@*` (the coverage badge
  feed), `ossf/scorecard-action@*` (the Scorecard publish, which must be
  self-contained).

Read or re-apply it:

```bash
gh api orgs/monumental-archive/actions/permissions/selected-actions
```

Like the rulesets (`docs/rulesets.md`), the org setting is the
enforcement and this is the record — no JSON mirror for six patterns.
Two mechanisms keep it honest, because GitHub enforces the allowlist at
`Set up job`, where a run dies before any step executes and nothing is
red until then:

- `lint:actions-allowed` judges with the enforcement copy in the belt
  (`belt/actions_allowed.py`, the one list the audit below reads too),
  so every repo fails a forbidden `uses:` in the gate. It lints composite
  actions (`.github/actions/*/action.yml`) as well as workflows — the
  blind spot that let `sigstore/cosign-installer` reach a live lab run
  (#207).
- `audit:actions-allowlist` reconciles the belt's copy with the live org
  setting every Monday, so widening or narrowing the setting cannot
  quietly disagree with what the gate enforces.

Widening the allowlist is a supply-chain decision: prefer a belt tool
(checksums, attestations, no install scripts) over a new action, exactly
as the toolbelt conventions say.

## Credentials

[`docs/rulesets.md`](../docs/rulesets.md) records the org's four Apps
and the refs each environment admits. The tag-mint and audit Apps have no
key: each trusts named workflow files on `main`. The org secrets are the release
and propose Apps' keys, `RELEASE_APP_PRIVATE_KEY` and
`PROPOSE_APP_PRIVATE_KEY`, and the `ZENODO_TOKEN` and `CODECOV_TOKEN`
upload tokens; the audits' two personal tokens, `AUDIT_TOKEN` and
`PACKAGES_TOKEN`, are secrets of the canon's `audit` environment, which
admits `main` alone (#3543).

## Notes

- **Applied 2026-08-09 via the settings UI** as configuration id `265775`
  (`monumental-archive-org-config-1`): enforced, and attached and
  `enforced` on all **8 public** repos (measured 2026-08-21). The REST
  API refused GHAS-marked fields without GHAS billing (HTTP 400) — but
  the **UI wizard creates the same configuration fine**. On any plan,
  apply by REST, and through the UI where the API refuses a field
  (HTTP 400); the JSON here is the reviewable record of what either
  route should set.
- `org-default.json` equals configuration 265775 field for field as
  returned by `gh api
  orgs/monumental-archive/code-security/configurations/265775`, with two
  deliberate exceptions: `name` and `description` are the record's own
  (live, the UI assigned `monumental-archive-org-config-1` and the
  autogenerated description "Created on August 9, 2026"), and the
  server-generated `id`/`url`/`html_url`/`created_at`/`updated_at`/
  `target_type` are not recorded. The live configuration has
  `secret_scanning_generic_secrets` (AI-detected secrets) at `not_set`,
  not enabled; malware alerts are not a field this API returns at all.
- **Private vulnerability reporting is a public-repo feature.** Both
  records set it `enabled`, but on a private member it is inert:
  the repo's `private-vulnerability-reporting` REST endpoint returns 404
  (measured 2026-08-21).
- New repos inherit the default automatically; **transferred** repos do not.
  Attaching is a required step of every repo migration — see the
  visibility rule above for which shape.
- Dependabot **reachability analysis** (#2222) is on in
  `org-default.json`: it is free, labels alerts without opening pull
  requests, and so cannot compete with Renovate. It is off in
  `org-private.json`: no price is published for after the preview, and
  a repository's `security_and_analysis` does not report it, so a
  later charge on a private member could not be seen.
- Dependabot **version updates** are deliberately absent: they are per-repo
  `dependabot.yml` territory and Renovate owns version PRs org-wide.
- Dependabot **security updates** are off; Dependabot **alerts** are on
  (#1146). Renovate's advisory path is the remedy: it reads the alerts
  and skips the release age and the schedule (`default.json`,
  `vulnerabilityAlerts`). With security updates on, Dependabot opened
  duplicates of Renovate's own pull requests, outside the org's commit
  template, red where Renovate's twin was green (seen 2026-11-13 in
  monumental-archive, stele and iiif-server). One updater, one
  template. The accepted cost: Renovate cannot remediate an advisory in
  a transitive cargo dependency (#667), and Dependabot sometimes can.
  For that set `audit:blast-radius` remains the detector and the weekly
  lock file maintenance the delivery.
