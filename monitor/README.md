# court-monitor watchdog

Phase 1, step 1 of the court-ruling programme plan: an hourly AWS check that Project Air's daily
capture ran and captured cleanly, with email alerts. It reads this repository through the GitHub API
only; it never writes to the repository and touches no frozen specification, results or data.

## What it checks (hourly)

| Check | Alerts when |
|---|---|
| `workflow_disabled` | the `air` workflow is no longer active (GitHub disables schedules in quiet public repos) |
| `run_missed` | no `air` run started for the latest Mon to Fri 22:37 UTC slot, 12 hours after the slot |
| `run_failed` | the slot's run finished with anything other than success (and no later rerun succeeded) |
| `commit_stale` | no commit under `data/air` since the slot, 12 hours after it (captured but not pushed) |
| `log_errors` | the latest `data/air/logs/capture_*.log` contains a failure line |
| `capture_missed` | an event in `data/air/events.csv` carries a "missed" note |
| `github_unreachable` | the GitHub API cannot be read, including an expired token |

`log_errors` matters because `scripts/air_capture.py` catches its own errors: a run can report
success while a minute or daily capture failed. The 12-hour grace reflects GitHub starting the
22:37 schedule five to seven hours late (observed November 2026).

Each problem is emailed once. A heartbeat goes out every Monday at 08:00 London time so that silence
can be trusted, and two CloudWatch alarms report if the watchdog itself errors or stops running.

Cost: Lambda, SSM Parameter Store and SNS email sit in the free tier; the two alarms are about
US$0.20 a month.

## One-off setup (AWS console, eu-west-2)

1. **OIDC provider.** IAM > Identity providers > Add provider > OpenID Connect.
   Provider URL `https://token.actions.githubusercontent.com`, audience `sts.amazonaws.com`.
2. **Deployment role.** IAM > Roles > Create role > Custom trust policy. Paste
   `iam/deploy-trust-policy.json`, replacing `ACCOUNT_ID` with your 12-digit account ID. GitHub sends this repository's subject with its numeric owner and repository IDs (`repo:phykit@134169215/act-trigger@1431613267:...`), and the policy must match that form. Name the
   role `gha-court-monitor-deploy` (not `court-monitor-...`, which would let the role edit itself).
   Add an inline policy from `iam/deploy-permissions-policy.json`. Copy the role ARN.
3. **GitHub token (optional but recommended).** Create a fine-grained token for
   `phykit/act-trigger` only, with Actions: read and Contents: read. In Systems Manager > Parameter
   Store, create `/court-monitor/github-token`, type SecureString, value the token. Without it the
   watchdog reads anonymously, which works for this public repository but can be rate-limited.
   When the token expires the watchdog sends a `github_unreachable` alert.
4. **Repository settings** (Settings > Secrets and variables > Actions):
   secret `AWS_DEPLOY_ROLE_ARN` = the role ARN; secret `ALERT_EMAIL` = the alert address (a secret, so that GitHub masks it in the public logs).

## Deploy and test

Actions > monitor-deploy > Run workflow:

1. `deploy`. Then confirm the "AWS Notification - Subscription Confirmation" email.
2. `test-alert`. A test email should arrive within a minute.
3. `check-now` (optional) runs the checks once and prints the status.

## Running locally

```
python -m unittest discover -s monitor/tests -v
cd monitor/watchdog && DRY_RUN=1 GITHUB_TOKEN=... python -c "import app; print(app.handler({}))"
```

## Not yet included (deferred until the Tide and Moon-T gate)

Court-source pollers, name matching, the S3 second capture and the daily digest (plan Phase 1,
steps 2 to 5). Tide is not checked while it is parked; add `tide.yml` when it is unfrozen.
