# Deployment and data management

[简体中文](deployment.md) · [English quickstart](quickstart.en.md) · [Architecture](architecture.en.md)

| Use case | Recommended starting point |
| --- | --- |
| Explore or use Foliorill yourself | [Run locally](../README.en.md#run-locally) with one command and a private library. |
| Operate a long-running single-server installation | Docker Compose or a Python service, persistent storage, HTTPS and a tested recovery procedure. |
| Run at the edge | [Workers, D1 and R2](#edge-deployment), on your own resources. |

## Download and verification

Download the versioned Foliorill source ZIP and matching `.sha256` file from the [official releases](https://github.com/W-SING-HUNG/Foliorill/releases/latest). Keep them together. The checksum applies to the project's named asset, not GitHub's automatically generated “Source code” archive. The first field of the checksum file is the expected 64-character hexadecimal digest. Substitute the actual downloaded filename below:

- Windows PowerShell: `Get-FileHash -Algorithm SHA256 -LiteralPath './Foliorill-VERSION-source.zip'`; compare the Hash field, ignoring letter case.
- macOS: `shasum -a 256 -c Foliorill-VERSION-source.zip.sha256`.
- Linux: `sha256sum -c Foliorill-VERSION-source.zip.sha256`.

Extract after the digest matches. If you downloaded `-compact.zip`, use its own checksum. Both named archives contain the same source files.

## Local installation location

The launcher creates a Python environment inside the project. `PIP_TARGET`, `PIP_PREFIX`, `PIP_ROOT`, `PIP_USER` and `PIP_PYTHON` cannot redirect installation away from that environment. Customized package mirrors, proxies and offline package sources still work.

If the launcher reports a global installation location in a pip configuration file, disable file-based configuration for this launch: on macOS / Linux use `PIP_CONFIG_FILE=/dev/null python3.12 scripts/start.py`. On Windows, open a fresh PowerShell, run `$env:PIP_CONFIG_FILE='nul'`, then `py -3.12 scripts/start.py`; close that terminal afterward. If you usually select a mirror through such a configuration file, set `PIP_INDEX_URL` in the same terminal. Neither system configuration changes nor library deletion is required.

## Language, regional format and local resources

One installation provides English and Simplified Chinese. It needs no translation service, online translation requests or additional runtime dependency. Keep `locales/`, `web/localized/` and `web/record-kinds.json` with the program: these provide language resources for pages, account mail and exports. The Docker image includes the resources; the Worker build bundles the pages and vocabulary. Public pages select a language from a valid `?lang=en` parameter, the site's remembered language or the browser language, falling back to Simplified Chinese. Private pages use the remembered site preference or browser language. Account settings also offer China, United States and United Kingdom regional formats independently. Language and regional formatting change presentation, not stored item values, original documents or currencies.

The complete source release includes generated assets and is ready to launch. When editing language resources, run `python scripts/build-locales.py` from the project root to rebuild the English pages and browser catalog, followed by `python scripts/build-locales.py --check`. Rebuild the Worker with `npm run build:worker`.

Before a public rollout, exercise account flows, the workspace, receipt upload and download, service-packet output, handoff cards and recovery in both languages. Check the phone, tablet and computer layouts. When SMTP is enabled on a self-hosted installation, initiate registration verification and password recovery from Chinese and English pages separately and check the language received. The edge implementation does not send SMTP mail.

## Configuration checks

Use Python 3.12 from the source directory. The checker examines configuration syntax, relationships between settings and the current process's access to the data directory. It does not create directories, start a service, contact SMTP or other network services, or print mail credentials.

```bash
# Default local configuration
python scripts/doctor.py
# Compose, using the example local configuration
python scripts/doctor.py --compose --env-file .env.example
# After preparing the production .env file
python scripts/doctor.py --compose --production --env-file .env
docker compose --env-file .env config --quiet
```

`PASS` means the format check passed; `WARNING` identifies something to verify; `ERROR` identifies configuration to correct; `INFO` provides information. Errors produce a nonzero exit status. Add `--json` for machine-readable output. Ordinary `.env` values are read directly; validate complex interpolation and multiline values through Compose itself. The current process environment takes precedence. Passing configuration checks does not verify DNS, TLS, mail delivery, actual storage reads and writes, or the running deployment. Complete the operational checks below.

## Single-server deployment

A Linux server with persistent storage is recommended. Start with Python 3.12, then connect an HTTPS domain. The SQLite database and original documents must persist together. Do not mount a single database into independent, uncoordinated servers. For higher concurrency, measure throughput and recovery on the intended host.

With Docker Engine and Compose installed:

```bash
cp .env.example .env
docker compose up --build --detach --wait --wait-timeout 180
docker compose ps
curl -fsS http://127.0.0.1:8000/api/health
```

The health endpoint checks required tables and storage configuration; it returns `{"status":"ok"}` when these checks pass. Compose binds the application's port to the local host, runs the application as an ordinary user, and uses a read-only application filesystem. `foliorill-data` holds service data; `foliorill-spool` holds temporary exports. For local use run the [launcher](../README.en.md#run-locally); for a long-running deployment use your Python service manager or Compose with the configuration below.

### External access

1. Terminate TLS at a reverse proxy, forwarding requests to local port 8000. The proxy must replace client-supplied forwarding headers. Set `FOLIORILL_TRUSTED_PROXY_IPS` to the proxy address actually seen by the application, which usually is not loopback on a container bridge. Do not set `*`. For a native Uvicorn process the equivalent option is `--forwarded-allow-ips`. An incorrect value can cause source rate limits to treat multiple visitors as one user.
2. Set `FOLIORILL_PUBLIC_ORIGIN` to the exact external origin, for example `https://items.example.com`, and set `FOLIORILL_SECURE_COOKIES=1`. Apply the settings with `docker compose up -d`. Verify your new domain before changing DNS or certificates. Host casing, default HTTP/HTTPS ports and a trailing root `/` are canonicalized to the browser origin; preserve an explicit non-default port. Use the ASCII `xn--` form provided by a registrar or browser for internationalized domain names, and brackets for IPv6. Configuration checks, account requests and calendar subscriptions use the same origin rules.
3. Allow an individual upload request of up to 13 MiB through the proxy, and configure appropriate connection rates, timeouts and concurrency. Test sign-in, upload, download and active handoff cards after deployment.
4. Application access logging is disabled by default. Redact tokens from handoff and calendar-subscription addresses in proxy and CDN access logs, traces and error monitoring. Do not record complete `/p/`, `/api/public/` or `/calendar/` paths, Cookies or form bodies.
5. Before opening public registration, publish your operator details, support contact, data-deletion process and backup-retention period. Verify mail delivery and conduct a recovery exercise before opening access.

### Native reverse proxy example: Caddy

If Caddy receives visitors' HTTPS requests directly, without another proxy in front, use the supplied [Caddy configuration example](../deploy/Caddyfile.example). It puts the application's loopback port behind Caddy, uses Caddy's default trusted-forwarding-header rules and filters request objects from runtime logs. The application still applies its individual upload-size limit. The example compresses public scripts, styles, JSON presentation resources and SVGs for compatible clients. Account pages, API replies and original documents are outside this rule. It does not enable access logs or distribute a Caddy binary.

Follow the [official Caddy installation documentation](https://caddyserver.com/docs/install) to install Caddy on the host. Check domain DNS, the ports required for TLS and the background application service. Set `FOLIORILL_DOMAIN` to a domain you operate and use the same `FOLIORILL_PORT` for the proxy and application. The example `Caddyfile` is a complete standalone configuration; merge the site block and global logging configuration carefully into any existing Caddyfile, without duplicating global sections.

```bash
FOLIORILL_DOMAIN=items.example.com FOLIORILL_PORT=8000 \
  caddy validate --config deploy/Caddyfile.example --adapter caddyfile
```

After substituting your domain, supply both environment variables and the validated configuration to your chosen Caddy service manager. Set `FOLIORILL_PUBLIC_ORIGIN=https://items.example.com` and `FOLIORILL_SECURE_COOKIES=1` on the backend service. For a native application use `FORWARDED_ALLOW_IPS=127.0.0.1`. For Compose, determine the proxy address the application actually sees before setting `FOLIORILL_TRUSTED_PROXY_IPS`; the bridge gateway can often be inspected with:

```bash
docker inspect "$(docker compose ps -q web)" --format '{{range .NetworkSettings.Networks}}{{.Gateway}}{{end}}'
```

If a CDN or another proxy is in front, follow the [Caddy reverse proxy documentation](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) to trust the actual previous hop and verify source-based rate limits and TLS. Do not recreate unredacted paths or headers in another log collector. Before rollout, use the real HTTPS domain to test account creation, attachment upload and download, and handoff. Developers can run `CADDY_EXECUTABLE=/path/to/caddy python tests/https_proxy_smoke.py` for an isolated loopback TLS exercise; it does not change system certificates or expose a public service.

### Accounts and calendar subscriptions

`FOLIORILL_VERIFY_EMAIL=1` enables registration-email verification and password recovery for already verified addresses. Without it, email is a sign-in identifier, and recovery uses the one-time recovery key. Calendar snapshots are available as downloads. To enable live subscriptions on a self-hosted installation, configure `FOLIORILL_CALENDAR_SUBSCRIPTIONS=1` together with a valid HTTPS `FOLIORILL_PUBLIC_ORIGIN`. External calendar services must be able to access that deployment; use a downloaded snapshot when access is privately gated. The receiving calendar controls refresh timing. A subscription URL is a credential for reading upcoming dates: rotate or revoke it as needed. Revocation does not erase a snapshot already imported into another application.

#### Self-hosted SMTP configuration

Set these values in the service environment and restart the service. See also the [account reference in Chinese](accounts.md).

| Variable | Meaning |
| --- | --- |
| `FOLIORILL_VERIFY_EMAIL` | `1` requires verification for new sign-ups and enables recovery for verified addresses; default `0`. |
| `FOLIORILL_SMTP_HOST` | Mail service hostname. |
| `FOLIORILL_SMTP_MODE` | `starttls` (default) or `tls` (TLS on connection). |
| `FOLIORILL_SMTP_PORT` | Defaults: 587 for STARTTLS, 465 for TLS. |
| `FOLIORILL_SMTP_FROM` | Sender approved by the mail service, such as `accounts@example.com`. |
| `FOLIORILL_SMTP_USER`, `FOLIORILL_SMTP_PASSWORD` | Set both if authentication is required. Use the deployment's secret management, not the repository. |

TLS certificates are verified. A development loopback mail receiver can use `FOLIORILL_SMTP_MODE=loopback`; it requires an explicit loopback IP such as `127.0.0.1` and must not use authentication credentials. Once a production sender is configured, use an address you control to exercise code delivery, account creation, verified status, password recovery, termination of old sessions, reset notifications and retry when mail cannot be delivered. Verify SPF, DKIM, DMARC and provider quotas. Mail-server acceptance is not proof of inbox delivery. Verification and recovery codes expire after 10 minutes and are single-use; recovery replaces the password and recovery key and invalidates old sessions. Unknown and unverified addresses receive the same outward recovery-request status as verified ones, but are not sent recovery mail. Enabling verification does not transfer existing accounts to an email owner. The Worker deployment does not send SMTP mail.

Use HTTPS for external service access. A valid HTTPS `FOLIORILL_PUBLIC_ORIGIN` enables secure account Cookies with the `__Host-` prefix; `FOLIORILL_SECURE_COOKIES=1` can also be set explicitly. The application hashes passwords with scrypt (`N=32768, r=8, p=3`) and a random salt. Session tokens are random, HttpOnly and SameSite; the server stores token digests. A session expires after 30 days or 14 days of inactivity, and each account retains at most its latest 12 sessions. Manage signed-in devices in account settings; removing a device requires its next request to sign in again. Changing the password signs other devices out, and rotating the recovery key requires the current password. Keep the recovery key separately from item archives. Account deletion removes owned records, attachment indexes, access links and sessions; already downloaded or independently saved copies are not recalled, and existing offline backups expire according to your retention policy. Different installations have independent accounts and sessions. Enterprise identity providers, third-party sign-in and payment processing are not part of the account flow.

### Capacity

Each account supports up to 1,000 items and a total of 128 MiB of original documents. Each item can have 12 files of up to 12 MiB each, in PDF, PNG, JPEG or WebP format, and up to 500 service records and 500 follow-ups; the account-wide limit is 5,000 for each of records and follow-ups. Archived items, their originals, records and follow-ups still count toward these allowances. Each self-hosted process checks and decodes at most two original files at once, and image dimensions remain bounded. When deploying multiple processes, plan memory and temporary disk for verification, uploads and backups in each process; compressed file size does not represent decoding memory. Import batch receipts remain attached to the account to prevent a network retry from inserting duplicate items. Include receipt storage in database planning rather than deleting it separately. Individual item ZIPs can contain original documents. Reserve temporary disk according to the number of concurrent exports, separately from database, archive and backup storage. For example, allow at least 1 GiB of temporary headroom for four near-limit exports. Do not store backups on the disposable spool volume; after an interrupted service, check spool usage and verify that space is released as download processes finish. Alert on low disk space, response errors, latency and backup failures.

### Original-file deletion and pending cleanup

On a self-hosted installation, deleting an item, original or account first removes access in a database transaction and then removes the corresponding file. If the operating system temporarily holds a file open and prevents removal, a durable cleanup task is kept and retried every 30 seconds while the service runs, processing at most 128 files per pass. Account deletion can prioritize its own originals in batches. Administrators can inspect the backlog with the read-only query `SELECT count(*) FROM item_discard_queue`, without inspecting filenames or personal data. Do not remove queue entries by hand. If the backlog persists, inspect storage permissions and other processes that may be holding files open.

Instance backups contain only originals still associated with records; they do not reintroduce deleted files awaiting cleanup. Older applications lack the background retry loop. Before rollback, keep a full post-upgrade backup and stop the service, then use the verified pre-upgrade backup with its corresponding older version if appropriate. New records added after upgrade do not automatically exist in the old backup; plan their migration first.

## Move your full personal library between installations

**Browser.** Sign in to the source account. Open **Backup & transfer**, prepare the full archive and download its ZIP. Keep the file safe, create an empty destination account on the target deployment, and select the ZIP there. Review library counts and the destination account before restoring. If paused or interrupted, retain the original ZIP and select it again in the same browser, site and account. The first recovery write checks that the destination account is empty in the same transaction. Suspend other edits on that account during recovery. If no items have been written, you can discard unstarted local recovery progress while the account is empty. The browser needs file-integrity features in a secure context and Web Locks. Use HTTPS remotely; local loopback HTTP is supported. For browsers without these features, use the CLI. The personal archive includes active and archived items, service records and originals, with explicit record-to-original links on compatible deployments; it excludes passwords, devices, recovery keys, old handoff links and calendar subscriptions (including their language preferences).

**Command line.** `scripts/personal_archive.py` works for a desktop user without server-disk access or administrator privileges. It exports all items (including archived ones), service records, original documents, their file index and supported explicit relationships for the signed-in account. Store the complete archive privately. It does not transfer credentials, recovery keys, devices, sessions, calendar subscriptions or previously created handoff links.

```bash
python scripts/personal_archive.py export https://old.example.com ../my-items.zip
python scripts/personal_archive.py inspect ../my-items.zip
python scripts/personal_archive.py restore https://new.example.com ../my-items.zip
```

Keep the archive outside the source repository in a private directory. Substitute site origins where you can sign in, and enter the corresponding credentials when prompted; password input is not echoed. Export does not modify the source account. Use a newly created, empty destination account. The tool validates the archive and shows a preview; it writes only after you enter `RESTORE`. If interrupted, retain `my-items.zip.restore.json` and, for a V3 or V4 archive, its accompanying `.parts-…` or `.parts-v4-…` progress directory if present, alongside the archive and rerun with the same target and archive. The `--state` option selects a different progress-file location. The tool resumes, rather than rolling back or deleting what has already been written. If an abnormal exit leaves a `.lock` file, verify that the restoration process has stopped before removing the lock as instructed; retain the progress file and its part directory until verification is complete. The CLI retains completed progress to verify the same archive again. Both files contain private information. Restored items receive new identifiers.

Deployments with the complete follow-up restoration protocol export `foliorill.personal/4`, preserving archive state, explicit links, follow-ups and their record references. Deployments supporting only relationships export `/3`; compatible older deployments still export `/2`. Both `/1` (active items) and `/2` remain readable, but neither carries relationships; no historical association is guessed. V3 requires a destination supporting both relationships and identity-based recovery, and is never silently downgraded even if it contains zero links. Older tools cannot read V3, and a V2 archive produced by an older tool against the new service does not preserve links. Existing V1/V2 archives still follow their established compatibility rules; a destination receiving archived items must support archive status. V3 restoration records the exact new identifiers from authenticated receipts before recreating links. V4 also restores each follow-up with its exact source and completion record references and requires full corresponding destination support. V1–V3 do not contain follow-ups, and archives created with older tools omit them; use the updated backup tools. Incomplete capability support never silently downgrades an archive. Unexpected writes stop restoration rather than overwriting or guessing. Account passwords, sessions, handoff URLs and calendar subscription URLs do not migrate. Pause editing both libraries during transfer and inspect restored records and original files afterward. Destination services version 1.4.0 and newer atomically verify the empty account when the first restoration batch is committed, preventing concurrent writes from blending into restoration. Earlier compatible services check the account before restoration but lack this cross-device atomic safeguard; suspend other imports and edits throughout. Use HTTPS remotely and loopback HTTP for local development. If an outer hosting platform requires its own authentication, the CLI may not reach the product API; it is intended for installations where the API is accessible to the user.

**Integrity of existing records.** Current archive tools do not rewrite historical text values or remove existing trailing bytes from valid originals. Restoring such historical values between deployments requires a destination that supports exact preservation; the compatibility check rejects an unsupported target before writing, rather than silently altering the data. Ordinary compatible older archives can still be restored as before. If an incomplete, damaged or unverifiable original is found, the tool identifies its item and filename: it does not claim to have made a fully restorable personal archive, delete the file or silently skip it. Keep the source records and download the original file separately; self-hosting administrators can also preserve the raw bytes with a complete instance backup. Do not crop, compress or alter an original merely to hide a failed integrity check.

## Self-hosted instance backup and recovery

`FOLIORILL_DATA` selects the data directory; by default it is `data/` in the project, containing `foliorill.sqlite3` and `item-files/`. Verify existing filesystem permissions. A data directory can use mode 0700 with process umask 077; restrict backups to the operators who need access. The instance archive contains all accounts and original documents: keep it private, use encrypted backup media and restore only on a trusted device. This is not the same format as the individual item ZIP available to users.

1. Stop all services writing to the data. With Compose, `docker compose stop web`, create a new empty directory outside the repository (for example `mkdir ../instance-copy`), then `docker compose cp web:/data/. ../instance-copy/` from the stopped container. Restart the service once the consistent copy is complete. Use a new name for each copy instead of mixing backups. For a Python deployment use the actual stopped-service data directory.
2. Run the following from the project directory. Substitute real paths outside the repository and a fresh archive filename for each backup:

   ```bash
   python scripts/backup.py create ../instance-copy ../backups/foliorill-2026-12-28.zip --service-stopped
   python scripts/backup.py verify ../backups/foliorill-2026-12-28.zip
   python scripts/backup.py restore ../backups/foliorill-2026-12-28.zip ../restored-data
   ```

3. Backup creation checks database integrity, record references and the length of every registered original. Missing originals cause it to stop without altering existing data. `verify` exercises the same restoration checks in a private temporary directory, checking the length and SHA-256 of every file in the ZIP and removing the temporary copy when complete; `--scratch-dir` can select an existing writable private directory if space is limited. The backup excludes uncommitted uploads and expired orphan originals. Extra files contained in older instance archives are checked but not written during restoration. New original files have an upload-time SHA-256, and older files with upload receipts are checked against those receipts. Creation, verification and restoration reject a mismatch even when the length is unchanged; they do not publish a bad backup or overwrite the original directory. Old originals without a recorded upload checksum can still be restored; compare their content with the original you hold. If there is a discrepancy, retain the current data directory, recover an available historical backup to a separate directory, compare them, and decide how to recover the original files.
4. Restore accepts only a target directory that does not already exist. It performs the same integrity and file checks. Start a separate local instance from the new directory, sign in with an authorized test account, and check records, originals and export paths before switching the service's data path. For containers, confirm the directory is accessible only to the effective service identity, such as UID 10001. The backup filesystem needs hard-link support (such as common Linux filesystems or NTFS) so that the complete archive is committed atomically without overwriting an earlier archive.
5. Keep a recoverable backup set before each major upgrade and record recovery time. Do not run `docker compose down -v` against an in-use service: that deletes Compose-managed volumes.

### Verify a restored copy with Compose

The commands below use Linux as an example. Restore first into a new real directory. Check permissions on that copy: container UID/GID 10001 must be able to read and write it, while other users must not have access. Do not change the original named volume. Set `FOLIORILL_RESTORED_DATA` to its absolute path. The example keeps the original volume and runs the restored copy as a separate project on a separate port.

```bash
FOLIORILL_RESTORED_DATA=/srv/foliorill/restored-data \
FOLIORILL_PORT=18000 FOLIORILL_PUBLIC_ORIGIN= FOLIORILL_SECURE_COOKIES=0 \
FOLIORILL_VERIFY_EMAIL=0 FOLIORILL_CALENDAR_SUBSCRIPTIONS=0 \
docker compose -p foliorill-restore -f compose.yaml -f deploy/compose.restore.example.yaml up --build -d --wait
curl -fsS http://127.0.0.1:18000/api/health
```

Open port 18000 only on loopback. Use an authorized account to verify existing items, service records, downloaded original bytes, existing handoff links and account-recovery methods. External mail and calendar subscriptions are disabled temporarily so the recovery exercise neither sends real mail nor exposes existing subscription links. Stop the independent project afterward:

```bash
FOLIORILL_RESTORED_DATA=/srv/foliorill/restored-data \
docker compose -p foliorill-restore -f compose.yaml -f deploy/compose.restore.example.yaml down
```

Keep the original data volume before switching. Stop the primary service completely, then use its existing project name, bound directory, port, HTTPS and reverse-proxy configuration to start the verified restore. The example refuses to create an empty directory if the specified bind-mount path does not exist.

## Upgrade from an older version

### Upgrade an existing self-hosted installation

1. Retain the old source, service configuration and data location. Set a short maintenance window, suspend writes, and create a timestamped full backup using the instance-backup instructions. Keep the archive and `.env` outside the source repository.
2. Extract the target version into a new directory without overwriting the old directory or `data/`. Use a fresh Python 3.12 virtual environment and run `python -m pip install -r requirements.txt`. First run the new version on a restored copy:

   ```bash
   FOLIORILL_DATA=/srv/foliorill/restored-data \
   FOLIORILL_PUBLIC_ORIGIN= FOLIORILL_SECURE_COOKIES=0 \
   FOLIORILL_VERIFY_EMAIL=0 FOLIORILL_CALENDAR_SUBSCRIPTIONS=0 \
   python -m uvicorn app.main:app --host 127.0.0.1 --port 18000 --no-access-log
   ```

   Compose installations can instead use the independent restore project above. Sign in with an existing authorized account on the copy and create a service packet from an existing record. First startup automatically adds necessary database structures. Version 2.0.0 adds `calendar_locales`, recording subscription language and its last-change time. Old subscriptions default to Chinese, and their URLs, event identifiers, dates and time zones stay the same. An instance database backup includes this preference; a personal item archive does not include account or subscription configuration. Version 1.6.0 introduced upload receipts separate from original attachment records, allowing an interrupted upload to be retried safely without rewriting old originals. Earlier upgrades also add archive status and email-recovery records; no new accounts or re-uploaded originals are required. Archive status from version 1.3.0 is preserved; records from earlier releases default to active. Check old-account sign-in, items and originals, and existing handoff links. This is an authorized recovery exercise; do not create or delete records on production accounts.
3. Once checks pass, perform the actual switch. If the original installation resumed writes, stop it again and create a final backup. Point the new application at the existing persistent data directory. For Compose, retain the original project name, volume, HTTPS/proxy settings and port, then run `docker compose up -d --build --wait`. Check health, original-file downloads and key user journeys before restoring access.
4. If no new writes were accepted, a rollback can stop the new release and restore the old version with its verified pre-upgrade backup. If new or changed records exist, back up the current state and plan their migration: returning directly to the old backup loses those changes. Do not overwrite newer data files with older backups. When rolling back to 1.9.0, leave the new `calendar_locales` table in place: the old runtime displays Chinese calendar text while the existing subscription URL, items and originals continue to work. Re-upgrading makes the stored locale preference available again. Do not delete the new table or overwrite records added after upgrade. Older runtimes can read databases with the newer columns; those at version 1.2.0 or earlier do not distinguish archived items and may show them in the deadline list, so review reminders after restoring such a version. Version 1.3.0 does not include the email-recovery flow introduced in 1.4.0, although offline recovery keys still work.

## Edge deployment

The same pages can be hosted on Cloudflare Workers with a D1 binding named `DB` and a private R2 bucket binding named `BUCKET`. Create a separate empty database and private bucket for a new installation, back up existing resources, and use your own account and quotas. The source contains no resource IDs or deployment tokens.

1. Install Node.js 24 and Python 3.12 on the build machine. From the repository root, install the locked Node dependencies with `npm ci`. The deployed Worker does not run Python. Copy `deploy/wrangler.example.jsonc` to the project root as `wrangler.jsonc`, replacing the database name and actual ID, bucket name and Worker name.
2. Run `python scripts/build-locales.py --check`, `npm run check:motion`, `npm run check:shapes`, `npm run build:worker` and `npm run test:runtime`. These verify language resources, motion code and the shape module, bundle the same web resources into the Worker, and exercise real local Worker-runtime operations with isolated D1 and R2 bindings.
3. Wrangler is an optional deployment tool. The commands use the official [version 4.176.1](https://github.com/cloudflare/workers-sdk/releases/tag/wrangler@4.176.1) from the npm package registry without changing this project's lock file:

   ```bash
   npm exec --yes --package=wrangler@4.176.1 -- wrangler --version
   npm exec --yes --package=wrangler@4.176.1 -- wrangler d1 migrations apply DB --local
   npm exec --yes --package=wrangler@4.176.1 -- wrangler dev
   ```

   Check registration, upload, handoff and revocation. Confirm the Cloudflare account, Worker name, D1 database ID and private R2 bucket name. For production deployment authenticate Wrangler to your own account; run the following only against the confirmed target database and Worker, as they change the remote service:

   ```bash
   npm exec --yes --package=wrangler@4.176.1 -- wrangler d1 migrations apply DB --remote
   npm exec --yes --package=wrangler@4.176.1 -- wrangler deploy
   ```

   Apply `edge/migrations/` in numbered filename order and do not rewrite migrations already applied.
4. Keep the same production D1 and R2 bindings together when backing up and restoring. Restoring D1 history does not restore R2 originals. The example configuration schedules an hourly cleanup to retry failed object removals and reclaim interrupted uploads; authorization and usable download URLs are revoked first, with physical objects removed afterward. Inspect backlog with `SELECT count(*) FROM item_discard_queue`. If the host does not execute scheduled tasks, arrange operator maintenance and alerts. Test storage cleanup, backup copies and quotas regularly. Worker and self-hosted data layouts are different; database files are not interchangeable. Item metadata can be moved using the product's CSV format, and the personal-archive flow covers originals and service history.
5. Do not enable public URLs for the R2 bucket. Edge deployments offer product-owned accounts and offline recovery, but do not send verification mail. Live calendar subscriptions require explicit hosting configuration and public access to the subscription URL; otherwise use a one-off calendar file. Check the selected platform's current fees and quotas before paid changes or capacity expansion.

### Edge deployment upgrades

1. Record the old Worker version, bindings and migration state. Arrange a maintenance window with writes suspended. Use [D1 Time Travel and export](https://developers.cloudflare.com/d1/reference/time-travel/) to preserve a consistent database recovery point, and separately keep a corresponding private copy of R2 originals. A D1 recovery point does not restore R2; originals can be recovered only when both sides correspond.
2. Verify the new release in a separate test environment, retain existing D1 and private R2 bindings, and apply all pending migrations in order before switching the Worker. [0008](../edge/migrations/0008_receipt_uploads.sql) enables safe attachment-upload retry; version 1.7.0 adds [0009 original-file integrity](../edge/migrations/0009_attachment_integrity.sql) and [0010 calendar time zones](../edge/migrations/0010_calendar_timezone.sql). Version 2.0.0 adds [0011 calendar language](../edge/migrations/0011_calendar_locale.sql). Relationship support adds [0012](../edge/migrations/0012_event_attachments.sql) for explicit associations and precise recovery receipts. Follow-up support adds [0013](../edge/migrations/0013_item_actions.sql) for actions, same-item record references and identity receipts. Apply all pending migrations, including 0012 and 0013, before deploying the Worker. The health endpoint checks required tables. Use existing upload receipts to verify older originals rather than inferring their original hashes from stored copies; re-upload is not needed. Existing subscription URLs and event identifiers remain unchanged; subscriptions without a preferred language default to Chinese.
3. Recheck backups, target account and bindings right before switching. After deployment, verify existing accounts, original downloads, existing handoff cards and subscriptions, and new pages. If upgrade fails, preserve the current data before considering rollback to the older Worker. Do not immediately restore production D1 history or overwrite R2 objects, and do not overwrite data added after upgrade with an old backup. A Worker rollback does not undo applied migrations. When rolling back to 1.9.0, keep the table added by 0011: the older runtime produces Chinese calendar text, and re-upgrading restores the stored language preference. Before rolling back to a runtime without follow-up or relationship support, complete or stop any V4/V3 restoration and retain a full backup. Older runtimes do not expose actions, and their personal archive tools omit them. Retain the added tables and original records; removing referenced history only unlinks the corresponding action reference and does not delete the action. The older runtime will not expose relationships; deleting an event or original still removes its associated links, and older personal archive tools do not carry those links. Retain the added tables, receipts and originals. Re-upgrading exposes surviving links between records and originals. Do not delete the new tables. Releases 1.2.0 and earlier can read existing records but do not understand archive status and may show archived items in the active collection and calendar. Redeploying a release that supports archive status recognizes the preserved values again.

Official references: [Worker configuration](https://developers.cloudflare.com/workers/wrangler/configuration/) · [D1 migrations](https://developers.cloudflare.com/d1/reference/migrations/) · [R2 bindings](https://developers.cloudflare.com/r2/api/workers/workers-api-reference/).
