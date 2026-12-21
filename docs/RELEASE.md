# Release plan — MVP

Status: NOT RELEASE READY. This plan prepares CI and deployment; no provider resources, production credentials, migrations or live releases are modified by this change.

## CI automation

The GitHub workflow `MVP CI` runs on PRs and main pushes (and manually). It runs backend checks, isolated PostgreSQL runners, Angular checks/build and local browser E2E. No provider credentials are needed. The exhaustive mathematical evaluator test is opt-in and belongs to final validation. CI being green does not certify production Supabase connectivity or the live deployment. If CI has not executed successfully, do not mark a gate passed.

## Deployment topology and activation

- Vercel: repository root, `vercel.json`, Angular output `dist/apps/web/browser`; public `PUBLIC_API_URL` and `PUBLIC_WEBSOCKET_URL` are HTTPS/WSS origins. Git-triggered deployments are intentionally disabled in configuration until first release approval. Verify provider dashboard configuration before linking/importing: first deployment may create a live URL. Do not connect previews to production.
- Render: `render.yaml`, native Python, one instance and one worker. Auto-deploy remains disabled. No paid plan provisioning without owner approval; current blueprint specifies Starter (paid).
- Supabase: dedicated project; PostgreSQL session connection with TLS, not transaction pooling. Secrets only in the backend provider/controlled operator environment. Verify application backup and existing migration head. Never use production in CI.
- GitHub repository currently reported public although the accepted architecture originally specified private repository; owner should explicitly review visibility (do not change it without approval). Keep all secrets out of Git in either case.

## Release automation boundary

GitHub CI already automates validation on a change; production rollout is deliberately gated. Before activating any unattended release:

1. Require successful CI and completed final gate on the exact release commit. Protect main or a dedicated release branch and require review. Configure provider access privately; no production secrets in PR jobs.
2. Perform a controlled first deploy following the [runbook](features/009-deployment-configuration/deployment-runbook.md). Confirm app health and game smoke checks before sharing the URL.
3. For frontend-only compatible updates, enable Vercel Git-triggered production deployments only on the chosen release branch after approval; keep preview endpoints isolated. Coordinate API/UI compatibility.
4. For backend changes, one instance and one worker are insufficient to prove exclusive ownership during Render's zero-downtime replacement. Do not enable Render auto-deploy merely because CI passes. Establish a tested stop-before-start maintenance procedure (no concurrent owners and table closed/cashed out before migration), or implement durable actor fencing as a separate approved architecture change. Only then enable automated backend rollout behind the release gate, with serialized deployment, commit-specific status, health and smoke checks, failure stop and rollback. Never claim overlap protection from a DB revision check alone.

Official provider references: https://render.com/docs/deploys and https://vercel.com/docs/project-configuration/git-configuration.

## Final release gate (all pending at baseline)

- [ ] GitHub CI green on exact candidate; inspect test results and skipped tests.
- [ ] Isolated PostgreSQL migrations 0001–0005, wallet/seat race, lifecycle, timeout/restart tests pass; database cleanup verified.
- [ ] Exhaustive poker evaluator regression and critical privacy/idempotency/authorization checks pass.
- [ ] Production build and static assets, SPA deep links, HTTPS/WSS runtime config verified.
- [ ] Two-player browser flow incl. auth, funded seats, full hand, reconnect, cash-out and close; current Android Chrome/iOS Safari smoke.
- [ ] Actual Supabase connectivity, backup, migration head and non-destructive migration rehearsal verified.
- [ ] Confirm exact origins, production fail-closed behavior and single-owner strategy during deploy/restart; no exposed private data or secrets.
- [ ] Owner approves provider plans/cost, repo visibility, deploy and migration window.
- [ ] Controlled release + real endpoint health/smoke; record deployed commit, date, migration head and rollback plan (no destructive downgrades).

## Release record

No release verified yet. Add evidence and date for completed gates; record CI run URL, candidate SHA, checks, known issues and deployment results.
