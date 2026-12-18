# Monica v6 rewrite — fresh install, approval required

This is **not Monica Classic/v4 or Chandler/v5**. Upstream's latest source preview
is `v6.0.0-preview.2`; this deployment deliberately pins a **post-preview development
main-apache build**, not an invented release tag. Preview/development use was
explicitly accepted. Do not merge without rollout approval: the root app-of-apps
will discover this Application on master and auto-sync it.

## Image/source evidence

Resolved from official GHCR on 2026-12-18:

- Image: `ghcr.io/monicahq/monica:main-apache@sha256:407981c566802d16b9e5e1b4a9d167c6b1a1f8c484afd7364821708c4c91c5f3`
- Linux/amd64 manifest: `sha256:7e0da80c317fe585bc2a9e63e9b9be96b6c060d742c47c13d51c3b42c681180e`
- Source revision: `66dbe130f74d6a596ef4c07496768ebc12ef2ebc`
- OCI build timestamp: `2026-12-18T12:12:48.557Z`; PHP `8.5.14`.
- `6.0.0-preview.2-apache` registry lookup returned 404; no release tag assumed.
- Source: https://github.com/monicahq/monica/tree/66dbe130f74d6a596ef4c07496768ebc12ef2ebc
- Reviewed `resources/docker/apache/Dockerfile`, `.env.docker`, `entrypoint.sh`,
  `queue.sh`, `cron.sh`, `SetupApplicationCommand`, `config/database.php`,
  `trustedproxy.php`, `laravelcloudflare.php`, `monica.php`, and upstream tests.
  PostgreSQL is in the upstream test matrix; the image includes `pdo_pgsql`.
- PostgreSQL `18.6` matches existing repo deployments and stays on stable 18.x,
  not the pending PostgreSQL 19 major upgrade. Never change its major in place.

## Exact hostname evidence (no guessed suffix)

User spelling was **`Monica.thegriffiths`**. It is not silently used as a public
FQDN. Existing live routing establishes the old full hostname:

- `getent hosts monica.thegriffiths.ca` returned `172.20.0.7` (local split DNS).
- `getent hosts monica.thegriffiths` returned no match.
- `curl -I https://monica.thegriffiths.ca` returned HTTP/2 **302** with Location
  `https://proxy.thegriffiths.ca/auth/resource/98c202e8-128e-4ebc-ad34-060e23fba3e2?redirect=https%3A%2F%2Fmonica.thegriffiths.ca%2F`.
- Therefore APP_URL is `https://monica.thegriffiths.ca`, the existing protected
  Pangolin hostname the user authorized reusing, not a newly invented domain.
- Public Cloudflare DoH A lookup returned NOERROR/NODATA. This does **not** prove
  public Internet DNS readiness; check A/AAAA/CNAME and TLS externally at rollout.
- Existing resource UUID above is evidence of a matching route and auth gate,
  **not** evidence its old target or all access rules were inspected. No API
  credentials/session were available for supported dashboard/API readback.
  Do not recreate, take over unrelated resources, edit SQLite, or remove protection.

## Design and safety

- Fresh namespace `monica`, fresh PostgreSQL DB, new encrypted Longhorn PVCs,
  independent randomly generated APP_KEY/database password. **No migration,
  old Compose changes, old-volume reads/mounts, or production writes performed.**
- `longhorn-encrypted` verified live with reclaimPolicy **Retain**. Both PVCs and
  encrypted Secret carry `Prune=false,Delete=false`; back up the SOPS age keys
  offline. APP_KEY loss makes encrypted application data unrecoverable.
- One Recreate app pod with web, queue, scheduler sharing **only storage** RWO.
  Each container owns its own image-layer `bootstrap/cache`. Official entrypoint
  waits for DB, builds, migrates and seeds. `apache-checked` repeats fail-fast
  migration/seeding and config cache before Apache can answer `/up` (upstream
  setup does not propagate every nested Artisan return code).
- Workers wait for this pod's `/up`, then run `monica:setup --build --force` and
  `config:cache` independently, finally executing upstream `queue.sh`/`cron.sh`.
  OAuth keys are generated once on shared storage before workers start. Recreate
  prevents two web pods running migrations concurrently.
- Database-backed cache/sessions/queue; no Redis dependency. Production native
  login, account isolation, email verification and administrator roles preserved.
  Magic-link login disabled until real mail exists; no identity-header bypass.
- Default-deny ingress/egress. Web ingress only from Newt-labelled pods in `newt`.
  PostgreSQL ingress only from app-labelled pods in `monica`; app egress only
  DNS and DB. Backup jobs additionally need HTTPS (Garage + Kubernetes API) and
  verified API endpoints `192.168.11.101-103:6443` after ClusterIP DNAT.
- Trust only pod CIDR `10.42.0.0/16`, **not `*` or all RFC1918**; enforced Newt-only
  ingress is the identity boundary. Apache's broad RemoteIP/X-Real-IP rewriting
  is disabled so it cannot replace the peer before Laravel checks proxy trust.
  Cloudflare proxy-list fetch/replacement disabled. Validate forwarded HTTPS/IP
  through Newt after rollout; do not broaden proxy trust to hide a routing bug.
- SMTP later: **MAIL_MAILER=log means no actual email delivery**, including
  signup confirmation, reminders and password recovery. `MAIL_LOG_CHANNEL=stderr`
  makes messages available privately in container logs; restrict log access.
- Registration is enabled only **behind the intended Pangolin access gate**.
  Confirm there are no auth-bypass rules or unprotected public route before
  updating its target. Disable `MONICA_REGISTRATION_ENABLED` through a follow-up
  GitOps PR after intended users register if no further signup is wanted.
  When changing ConfigMap/Secret env later, also bump a pod-template annotation
  via GitOps so all three containers restart together (envFrom is not hot reload).

## Backups / recovery

K8up uses verified live operator endpoint `https://garage.nakunga.com` and
`naku-k8up/monica`, not a guessed B2 backend. Operator global credentials are
inherited, not copied. Nightly file backup includes storage (uploads and OAuth
private/public keys); raw PGDATA is **excluded**. PostgreSQL pod's
`k8up.io/backupcommand` emits a full `pg_dump --clean --if-exists --no-owner --no-acl`
with explicit DB/user/password environment. K8up's stdin SQL is normally named
`/monica-postgres.sql`; verify the actual Snapshot paths at first success.

Restore requires both storage + SQL + the **same persisted APP_KEY**. SQL must be
restored using `restic dump ... /actual-path.sql | psql`, not a PVC Restore CR.
Never restore raw PGDATA files from a running database. Follow `docs/backups.md`
for Argo-aware downtime choreography; do not let self-heal race a restore.

## Approval-gated rollout / acceptance checklist

1. [ ] Obtain explicit PR approval, review exact HEAD and green repository CI.
   No merge, Argo sync, kubectl apply or Pangolin changes are authorized by this PR.
2. [ ] Back up SOPS private keys offline; confirm resource UUID and its existing
   owner/hostname using supported Pangolin dashboard/API. Retain protection and
   intended user/group access; verify no unauthenticated bypass. Confirm public
   DNS/TLS for the exact APP_URL from an external network.
3. [ ] After authorized merge, let Argo reconcile; verify app Synced/Healthy,
   encrypted PVCs Bound, DB `1/1`, app **`3/3` Ready** without restarts. Inspect
   migrations and the three role logs privately; never paste secrets/mail links.
4. [ ] From an existing Newt pod, GET `http://monica.monica.svc/up` -> 200 and
   `/login` -> 200 (without injected identity headers). Verify non-Newt ingress
   and non-app DB access are denied using separately approved test resources.
5. [ ] Only after backend readiness and gate check, update **the existing matching
   Monica resource**, via supported dashboard/API, to **http**, target
   **`monica.monica.svc`**, service port **80**, existing k3s Newt site. Read back
   exact resource, hostname, target, protection/access rules; do not touch unrelated
   resources. Recheck external unauthenticated request -> Pangolin auth redirect,
   authorized browser -> native Monica login, forwarded HTTPS/session cookies.
6. [ ] Authorized user signs up. Read confirmation email privately from web/queue
   logs, follow its link without sharing it. Log mail is bootstrap only; do not
   promise reminder/recovery delivery. Promote the existing verified user with:
   `kubectl -n monica exec deploy/monica -c web -- php artisan monica:make-administrator --email=<existing-user-email>`.
   This does not create a user, disable verification, or grant proxy users admin.
7. [ ] Observe actual worker processing and scheduler execution. Confirm uploads
   survive an approved pod restart, OAuth keys persist and Secret APP_KEY unchanged.
8. [ ] Run an approved one-shot K8up Backup (same backend and PodConfig as Schedule),
   require `Completed=True/Succeeded`, and read Snapshot paths/repository back:
   storage + SQL dump present, raw PGDATA absent. Test restore in a separate
   disposable environment before calling backups recovery-verified.
9. [ ] Decide whether to close registrations by GitOps PR. Configure/test SMTP in
   another PR; only then enable mail-dependent login/recovery/reminder promises.

## Validation performed before rollout

- All repository Kustomizations rendered with CI's kustomize v5.3.0 and a no-secret
  KSOPS stub; strict kubeconform v0.7.0 validation passed (CRD fallback catalog).
- Real SOPS decrypt/MAC and shape checks passed without returning/persisting clear
  production secrets: APP_KEY decodes to 32 bytes; DB passwords match.
- Official image index/config/source independently re-resolved, every pulled layer
  checksum verified, exact image extracted into local scratch. No Docker daemon,
  production namespace or remote host writes used for smoke tests.
- Isolated local user-namespace/chroot PHP smoke with a **different ephemeral key**
  and **SQLite only**: full setup/migrations, seeders, config cache, schedule list,
  empty queue one-shot and Apache syntax check succeeded. HTTP `/up` **200**,
  `/login` **200**, root **302 to HTTPS login**, Vite manifest **200**.
- This is **not** a Kubernetes/PostgreSQL/non-root Apache integration test. Live
  Longhorn scheduling/permissions, worker/scheduler continuous operation, native
  signup confirmation, Newt proxy headers, database backup/restore and Pangolin
  target change remain untested until approval. No production deployment claimed.
