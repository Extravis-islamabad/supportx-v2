# POC install on the customer's server (connected)

One page for the person installing a SupportX proof of concept on the customer's own server.
The server **has internet during the install** (Haider, 2026-12-11): the third-party images and
k3s come from their official sources, pinned by digest; **our three images come from the signed
bundle**, so the server never needs our registry token. Commands run on the server as root unless
a step says otherwise. Details behind each step are in [deployment.md](../deployment.md).

## Before the day

| Check | Needed |
|---|---|
| Server | 8 vCPU, 32 GB RAM, **250 GB SSD** (the pre-flight refuses under 200 GB), Ubuntu 24.04 LTS, static IP, time sync |
| Name and certificate | a DNS name for SupportX, and its TLS certificate (or accept our POC CA) |
| Network | inbound 443 (and 80 for the redirect); outbound HTTPS during the install |
| Backups | the customer's own S3 target or NAS, off this server (`init` refuses without one) |
| Mail | an SMTP relay |
| Paperwork | the signed POC agreement (no install before it), and the bundle's public key fingerprint from the release notes |
| From Extravis | the signed bundle folder, `supportx-install` and cosign, each with its sha256 from the release notes |

## The install

1. **Check what you received.** Compare `supportx-install`'s and cosign's sha256 with the release
   notes, then:
   ```sh
   supportx-install verify --bundle /media/supportx-<version> --key /secure/supportx-release.pub
   ```
   Any `refused:` line stops the install. Don't continue on a bundle that fails.
2. **Prepare the server:** `supportx-install init --bundle /media/supportx-<version>`. It runs
   the pre-flight (CPU, memory, disk, kernel, ports, time), installs k3s at the pinned version,
   imports our images from the bundle (hashed while copying), creates the secrets once (never
   printed), sets up TLS and asks for the backup target.
3. **Install SupportX:** `supportx-install up --bundle /media/supportx-<version>`. It installs the
   database operator and the chart, waits for each part by name, creates the first tenant and its
   admin, and registers the sign-in addresses for the customer's host. Its last line says ClamAV is
   waiting for its virus signatures: connected, it fetches them itself within minutes.
4. **Licence:** `supportx-install activate init`, then `supportx-install activate request`, and
   send the request file to Extravis. When the signed POC licence comes back:
   `supportx-install import-licence <file>`. The licence is time-limited and becomes read-only at
   its end date.
5. **Smoke test, on the customer's host name:**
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
  carry on from where they stopped, and never create a second key or secret.
- **Anything else:** collect one file and send it to Extravis:
  ```sh
  supportx-install support-bundle --out ~/supportx-help.tar.gz
  ```
  It holds logs and versions, redacted, and never secrets or Keycloak's logs
  ([deployment.md](../deployment.md), "Asking Extravis for help").
- **The licence shows read-only** (rebuilt cluster, or past its end date): sign-in, the admin's
  licence upload and the audit log still work. Ask Extravis for a re-issued licence and import it;
  no restart is needed.
- **Never** run `helm upgrade --force` or `kubectl replace` on the licence key Secret, and never
  change Temporal's shard count after the first install ([deployment.md](../deployment.md),
  "Temporal's shard count is set once").
