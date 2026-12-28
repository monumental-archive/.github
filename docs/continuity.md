# Access continuity

The organisation currently has one maintainer. This document is the
succession and break-glass record that OpenSSF Best Practices Silver
(`access_continuity`) asks for: what happens if the maintainer is
unavailable, and which single points of failure are accepted rather than
accidental.

## Assets and their recovery paths

| Asset | Held by | If the maintainer is unavailable |
| --- | --- | --- |
| GitHub organisation ownership | Carl Allen (2FA: TOTP + passkey + recovery codes, stored in Apple Passwords) | GitHub's [deceased user policy](https://docs.github.com/en/site-policy/other-site-policies/github-deceased-user-policy) or account-recovery flow; recovery codes are in the personal password manager, reachable by the estate |
| Tag-mint and audit Apps | No key exists: each trusts named workflow files on `main` ([`rulesets.md`](rulesets.md)) | Nothing to lose or to rotate. An org owner can add a policy to either. A dead tag-mint App is break-glass below |
| Release and propose App private keys | Org secrets, readable by all org repositories ([`rulesets.md`](rulesets.md)) | An org owner can rotate: generate a new key on the App, replace the secret |
| crates.io / npm ownership | Carl's registry accounts, trusted publishing only | Registry account recovery; no API tokens exist to leak or lose |
| Zenodo / DOI | Carl's Zenodo account; its API token is the org secret `ZENODO_TOKEN` | Zenodo support; DOIs already minted are permanent regardless. The token is minted again from the account and the secret replaced ([`runbook.md`](runbook.md) has its scopes); without a live one the `mint-doi` job of a release goes red, after the release is published |
| Codecov upload token | Org secret `CODECOV_TOKEN` | Take the token again from the org's Codecov settings and replace the secret. A dead one stops the coverage badge and turns its upload job red, which blocks no merge |
| Signing identity | No key exists — Sigstore keyless via `signer`'s workflow identity | Nothing to lose: identity is the workflow ref, recreated by the repository itself |
| `SOURCE_RULES_TOKEN` | Fine-grained PAT, `Administration: Read-only`, held in each repo's `source-attest` environment | Mint a replacement and re-set the environment secret; its scope list names every repo running the emitter, so it grows on each import (`source-track.md`, activation). Expiry is loud, not silent: `stele derive claims` refuses to claim from a blind read, so the next push after expiry goes red rather than under-claiming |
| `AUDIT_TOKEN` | Fine-grained PAT on every repository, `Administration` and `Contents: Read and write`, `Issues` and `Actions: Read-only`, held in the canon's `audit` environment | An org owner mints a replacement with the same grants (`org-settings.yml` says what each is for) and sets the environment secret again. Expiry is loud: the audits that read with it, in `org-settings.yml`, `pins-and-belt.yml` and `slsa.yml`, go red on their next scheduled run |
| `PACKAGES_TOKEN` | Classic PAT, `read:packages` and nothing else, held in the canon's `audit` environment | An org owner mints a replacement and sets the environment secret again. Expiry is loud: `repo-baseline check`, in `org-settings.yml`, reports that it cannot read the org's packages, and is red on its next scheduled run |

The last three rows are the design's three standing GitHub personal
tokens, all the maintainer's. Each stands because no keyless App can
replace it as it is, measured in
[#3622](https://github.com/monumental-archive/.github/issues/3622). An
App is shown a ruleset's bypass actors, which `SOURCE_RULES_TOKEN` and
`AUDIT_TOKEN` read, only when it holds organization `Administration:
write`, a wider grant than either token has. No route found gives an App
the list of the org's container packages, which `PACKAGES_TOKEN` reads.

## Break-glass: the tag-mint App dies

The `v*` tag ruleset lists the App as sole bypass. If the App is deleted
or its trust policies cannot be restored: an org owner disables the tag
ruleset, mints the tag by hand, re-enables the ruleset, and records the
event in the release notes. This is deliberate: the lock protects
against surprise, not against the owner.

**It is also a continuity-resetting event, and must be recorded as one.**
Disabling `org-release-tag` drops `ORG_SOURCE_RELEASE_TAG_MINTED` from
every source VSA emitted while it is off, and the spec resets that
control's clock from the next revision. The emitter degrades honestly by
itself — the claim is read from the live rules API, so the property is
simply absent and the VSA under-claims — but the *ledger* is manual:
append a boundary to the continuity ledger in
[`source-track.md`](source-track.md) with the timestamp and each repo's
first revision after it. The same applies to the ruleset disable in
[`expunging.md`](expunging.md), which already says so.

## Succession

If the maintainer is permanently unavailable, the intended disposition is
recorded in the estate: the organisation and its repositories are public
and archival by design — every repository is buildable from a public
clone, releases carry their own evidence, and nothing requires a secret to
*consume*. A successor maintainer needs only organisation ownership; every
other credential can be rotated or recreated from it, per the table above.

## Deliberate single points of failure

- One human. Tier-2+ Branch-Protection, two-person review, and Best
  Practices Gold are acknowledged as unreachable until a second maintainer
  exists ([`slsa-reference.md`](slsa-reference.md)); the controls that do
  not need a second human are all enabled anyway.
- One password manager (Apple Passwords) for the recovery material. Its
  own recovery is the estate's problem, documented there.
