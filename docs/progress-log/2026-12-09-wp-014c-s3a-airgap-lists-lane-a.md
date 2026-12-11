### 2026-12-09 — WP-014c S3a: what the offline bundle carries, derived and locked (lane A)

**Context:** the on-prem POC (one server, fully offline, AI off). Lane B owns the bundle layout and
the installer; this slice locks the inputs and checks them, with no release.yml change yet.

**Built:**

- **`values.yaml`:** keycloak, centrifugo, the CNPG postgresql image, seaweedfs, clamav, and
  temporal server and admin-tools are pinned by their image-index digest. They were resolved from
  the registries on 2026-12-09, and the existing NATS and Valkey pins were cross-checked the same
  way. Every install gets the pin, not only offline ones. The golden render is updated (image
  lines only).
- **`deploy/release/third-party.lock.json`:**
  - k3s v1.36.5+k3s1 (released 2026-09-30): the SHA-256 of the binary and the air-gap image
    tarball per architecture, from the project's published `sha256sum-<arch>.txt`, and of
    install.sh at that tag;
  - the prerequisite charts in lane B's order: CloudNativePG 0.29.1, cert-manager v1.21.3 (the
    Barman plugin's certificates need it), plugin-barman-cloud 0.8.1. Each has its SHA-256,
    namespace, release, digest-pinning values, and the Deployments to wait for;
  - the 19 third-party images by full name, tag and index digest, each with its source.
- **`deploy/release/third_party_images.py`** (standard library; helm by path):
  - `check-chart`: every rendered third-party image is in the lock by digest, and nothing in
    the lock is stale. chart-lint runs it on single-node and HA, with backups on and off;
  - `check-prereqs`: each pulled chart matches its SHA-256 and renders exactly the lock's images
    and Deployments (it caught a wrong wait name while being written);
  - `verify-k3s`: each k3s file against its pin;
  - `prereqs-index`: `charts/prereqs/index.json` for the installer.

**`supportx-install signatures --dir DIR`** (lane B asked for it; the installer is theirs, rule 8):

- loads ClamAV databases the customer fetched with freshclam;
- each must pass ClamAV's own signature check (`sigtool --info`, run in the ClamAV pod's image,
  "Verification OK."), because customer files have no checksum of ours to pin;
- every file is checked first, and one refused file loads none (the incoming copies are
  removed);
- docs: `deployment.md`, "ClamAV signatures offline" (fetch on a connected PC with official
  tooling only, load, refresh weekly, the alerts).

**Tests:** `deploy/installer/tests/test_third_party_images.py` (10) and `test_signatures.py` (8), offline (kubectl faked). In
`make installer-test`.

**Decisions:**

- ClamAV signatures are not bundled: redistribution isn't clearly allowed (item 80, Haider). The
  installer will import CVDs the customer supplies, verified by ClamAV's own signature.
- cert-manager ships because the POC always has backups, and the Barman plugin needs it.

**S3b and S3c (same branch, one PR for S3, as the coordinator asked):**

- **S3b, release.yml staging:**
  - prerequisite charts are pulled then checked, k3s files downloaded then checked, all before
    staging;
  - per architecture: the third-party OCI layout (`third_party_layout.py`: each index kept,
    the other architecture pruned, named by original reference), `charts/prereqs` with its
    `index.json`, and `k3s/`;
  - oras is installed by url and SHA-256;
  - two new workflow-test rules.
- **A real check without Docker:** oras 1.3.6 staged two real images. It found that oras lists
  child manifests untagged in the layout (fixed). Then a full real stage of all third-party
  images and k3s for amd64: 1.7 GB + 273 MB, about 2.0 GB, every check passing.
- **S3c, the `airgap` job in cluster.yml** (`deploy/airgap/ci-airgap.sh`): prepare, block
  egress (root and pods) before k3s, install from the files only, then prove. It is written but
  has not run yet (merge freeze).
- **Docs:** `deployment.md`, "Offline bundle: what it carries".
