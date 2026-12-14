# POC install on the customer's server (connected)

One page for the person installing a SupportX proof of concept on the customer's own server.
**Everything the install needs comes from the signed bundle**: our three images, every
third-party image and k3s, each pinned and checked. The server never needs our registry token or
Docker Hub. Internet during the install is optional (Haider, 2026-12-11): when it's there, ClamAV
fetches its virus signatures itself; without it, load them with `supportx-install signatures`
([deployment.md](../deployment.md)). Commands run on the server as root unless
a step says otherwise. Details behind each step are in [deployment.md](../deployment.md).

## Before the day

| Check | Needed |
|---|---|
| Server | 8 vCPU, 32 GB RAM, **250 GB SSD** (the pre-flight refuses under 200 GB), Ubuntu 24.04 LTS, static IP, time sync. **A dedicated server: no other users or workloads on it** (the install handles secrets as root on this machine) |
| Name and certificate | **one** DNS name for the server and a TLS certificate for that name (no wildcard needed; or accept our POC CA). The console, portal and sign-in all share it |
| Network | inbound 443 (and 80 for the redirect); outbound HTTPS is optional (ClamAV's online signature updates) |
| Backups | the customer's own S3 target or NAS, off this server (`init` refuses without one; its `--backup-local` is for test installs only) |
| Mail | an SMTP relay is **optional** for the POC: without it everything works except notification e-mails (new tickets, approvals, replies) |
| Paperwork | the signed POC agreement (no install before it), and the bundle's public key fingerprint from the release notes |
| People | the Extravis signer (Haider) reachable during the install: the licence is signed on the day, in minutes |
| Licence | nothing to prepare: the installation ID is produced on the day by `activation-request` |
| From Extravis | the signed bundle folder, `supportx-install` and cosign, each with its sha256 from the release notes |

## The install

Don't run `apt upgrade` (or unattended upgrades) on the server during the install: Ubuntu's
needrestart can restart k3s halfway through.

1. **Check what you received.** Compare `supportx-install`'s and cosign's sha256 with the release
   notes, then:
   ```sh
   supportx-install verify --bundle /media/supportx-<version> --key /secure/supportx-release.pub
   ```
   Any `refused:` line stops the install. Don't continue on a bundle that fails.
2. **Prepare the server:**
   ```sh
   supportx-install init --bundle /media/supportx-<version> --host <dns name> \
     --tls-cert <cert.pem> --tls-key <key.pem> \
     --backup-destination s3://<bucket>/supportx --backup-endpoint <url> --backup-keys-file <file>
   ```
   (`--self-signed` instead of the two TLS files for our POC CA.) It runs the pre-flight (CPU,
   memory, disk, kernel, ports, time), installs k3s at the pinned version and imports every image (ours
   and the third-party ones) from the bundle, hashed while copying, creates the secrets once (never printed) and sets up TLS and
   the backup target.
3. **Install SupportX:** `supportx-install up`. It installs the database operator and the chart,
   waits for each part by name, checks that the console and sign-in answer through the gateway,
   and ends with **"licence worker: checked the installation: a licence can be imported"** and the
   next commands. A re-run on a licensed server ends the same way and keeps its licence. It
   doesn't create a tenant yet. ClamAV fetches its virus signatures itself (connected), within
   minutes.
4. **Licence:** `supportx-install activation-request --out request.json` and send the file to the
   Extravis signer, who returns the signed POC licence in minutes. Then
   `supportx-install import-licence <file>`. The licence is time-limited and becomes read-only at
   its end date.
5. **First tenant and admin:**
   ```sh
   supportx-install first-tenant --name "<customer>" --slug <short-name> \
     --admin-email <admin's e-mail> --admin-first-name <first name> \
     --admin-last-name <last name> --org-domain <their domain>
   ```
   It creates the tenant, its admin and the starter catalog, and registers the sign-in addresses
   for the customer's host. **The admin's one-time password is shown once, on this terminal
   only.** Hand it over in person or by phone, never by e-mail or chat. It must be changed at the
   first sign-in.
6. **Smoke test, on the customer's host name:**
   - sign in to the console as the first admin;
   - raise an incident;
   - attach a file and check it's scanned (not left "scanning");
   - in the portal, sign out and sign in again.

   All four must pass before handing over.

## Tell the customer (known gaps for a POC)

- **Uploaded files have no backup yet.** The database is backed up continuously to their target;
  files are not.
- **Backups must leave this server.** A backup on the same VM doesn't survive losing the VM.
- **Restoring is manual:** switching to a restored cluster and resetting the event stream are
  done by Extravis.
- **Local AI is off.** Monitoring is basic: health checks, logs and the metrics endpoint.

These are acceptable for a POC with no production data.

## If something goes wrong

- **A step fails:** it names what failed. Run it again after fixing the cause: `init` and `up`
  carry on from where they stopped, and never create a second key or secret. A re-run of `up`
  stops ClamAV during the upgrade and starts it again. On a single server it also restarts each
  service once, one after another, so each is briefly unavailable.
- **`up` says an earlier helm operation was interrupted** (a closed session or Ctrl-C during
  `up`): run the command it names, then `supportx-install up` again. For `pending-upgrade`, that is
  `helm rollback supportx -n supportx --wait`. For `pending-install`, it is
  `helm uninstall supportx -n supportx --wait`. That is safe only because the first install never
  finished: no tenant and no data exist yet, and the licence key and generated secrets are kept.
  **If you are not sure this server never finished an install, don't uninstall:** stop and send
  a support bundle (below) to Extravis.
- **Anything else:** collect one file and send it to Extravis:
  ```sh
  supportx-install support-bundle --out ~/supportx-help.tar.gz
  ```
  It holds logs and versions, redacted, and never secrets or Keycloak's logs
  ([deployment.md](../deployment.md), "Asking Extravis for help").
- **`up` says the licence key is missing while its record is still there:** don't try to fix
  it yourself. Send a support bundle (below) to Extravis first. Then, as Extravis directs, run
  `supportx-install up --rebind-licence`, a new `supportx-install activation-request`, and
  import the licence Extravis re-issues. The installation is read-only until then.
- **The licence shows read-only** (rebuilt cluster, or past its end date): sign-in and the audit
  log still work. Ask Extravis for a re-issued licence and import it with
  `supportx-install import-licence <file>`; no restart is needed. (This POC has no licence upload
  screen.)
- **Never** run `helm upgrade --force` or `kubectl replace` on the licence key Secret, and never
  change Temporal's shard count after the first install ([deployment.md](../deployment.md),
  "Temporal's shard count is set once").
- **Install and upgrade only with `supportx-install up`;** never a hand-run `helm install/upgrade`
  (it must use `--wait`, or the sign-in-addresses hook races the database).
