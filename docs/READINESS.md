# Deployment requirements

Use the checks below to prepare an environment for its intended workload. Run the release workflow against the exact source revision being deployed.

| Area | Current evidence | Remaining gate |
| --- | --- | --- |
| Local workflow | API tests and full five-stage container demonstration | Real repository task acceptance |
| Operator console | Six-view Node render/logic checks | Browser interaction, mobile visual and accessibility checks |
| Persistence | Backup/restore, concurrent run creation and container restart | Restore rehearsal and disk/retention policy in deployment |
| Tenant roles | Cross-tenant and role regression tests | Individual identity, tenant lifecycle and deployed isolation review |
| Delivery | Local Git patch tests and mocked PR/rollout contracts | Authorized live PR and deployment/rollback qualification |
| Model execution | Structured-response and endpoint contract tests | Provider credentials, real quality/billing evidence and adapter wiring |
| Learning | Paired evaluator, held-out gates, idempotent watcher and UCB tests | Trusted real outcomes, candidate generation and controlled promotion |
| Native scheduling | Rust debug/release tests and Clippy checks and resident-memory microbenchmark | Broker integration, warm pools, forecast error and realistic concurrency |
| Packaging | Wheel/sdist recipes and isolated install smoke | Matching build/CI results and artifact integrity |

[VALIDATION.md](VALIDATION.md) describes the release checks and measurement boundaries.

### Check an existing pull request without publishing

From the source root with an authenticated GitHub CLI, use the original
delivery record for the repository, branches, full commit and PR number.

```sh
python -m scripts.check_delivery OWNER/REPO HEAD_BRANCH BASE_BRANCH COMMIT_SHA PR_NUMBER
```

The check only lists PRs. A unique open or merged match must have the
recorded number and commit. On missing, ambiguous or conflicting evidence,
inspect the provider and journal before retrying. This check cannot establish
creation idempotency, CI success, review approval or rollback readiness.

If a worker lost the creation response before recording the PR number, run
`python -m scripts.recover_delivery JOURNAL OWNER/REPO COMMIT_SHA` from the
source root. Use the original private claim and independently verified SHA.
This read-only lookup reports the matching URL without proving who created
it. A missing result may reflect delayed visibility. Preserve the journal,
check GitHub and repeat only the lookup. Never clear the claim to force a retry.
