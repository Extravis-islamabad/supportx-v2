# The installer's modules sit beside supportx_install.py (no package); a step's ok is a plain
# positional flag (answer.add(name, ok, detail)); BundleChanged carries its file's name.
# ruff: noqa: INP001, FBT003, EM102, TRY003
"""`supportx-install init` and `up`: one server, k3s, SupportX (POC; Haider 12-11; WP-014c).

**init** (as root, once per server; a re-run resumes):
1. the bundle's signature (the same check as `verify`), then every file it uses is hashed while
   it is read, so nothing changed after `verify` is installed;
2. pre-flight: 8 vCPU, 30 GiB memory, 200 GB free for k3s's data, kernel 5.15+, ports 80/443/6443
   free, the clock synchronised (refused before any change, exit 2);
3. helm at the pinned version (online: downloaded, its SHA-256 pinned here);
4. k3s from the bundle (binary, its system images, install.sh), then the node Ready;
5. our three images imported into k3s's containerd under the names the chart pins (no registry
   and no token on the customer's server); offline also the third-party images;
6. the namespace and its Secrets (the bundle's secrets.sh: created once, never printed, never
   overwritten), the TLS certificate (the customer's, or a CA made here for the POC), and the
   backup target's keys (a Secret of their own; `--backup-local` opts out, loudly).

**up** (as root, after init; re-runnable): the prerequisite charts (CloudNativePG, cert-manager,
Barman Cloud) from the bundle, then the SupportX chart with values-single-node, values-poc (when
the chart has it), the bundle's image digests and this site's values, with ClamAV at 0 copies
and `helm --wait` (so the post-install hooks find their database; #869's order), then ClamAV
started; each rollout is waited for in turn and a failure names it; ClamAV's state in one line;
the next commands (the licence, then the first tenant).

`--mode online|offline` is the one switch for the network (never a branch in the app). Images
and k3s always come from the bundle; online lets ClamAV fetch its own signatures, offline ends by
asking for `supportx-install signatures`.
"""

from __future__ import annotations  # runs on the host's python3, 3.9 too (lane B's rehearsal)

import hashlib
import io
import json
import os
import platform
import re
import shutil
import socket
import tarfile
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO

import install_steps as st

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Iterator

CHUNK = 1024 * 1024
ARCHES = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
# helm, pinned (the CI's version). The SHA-256s are of the release tarballs, checked here.
HELM_VERSION = "v4.3.1"
HELM_SHA256 = {
    "amd64": "0403a88ae20913d11b10a2467b50087721fea7581736da6b9d3992f5357fe54b",
    "arm64": "8cf8f66ecbc252ac8f7f06cca68aba88508ddfde3a6a34feb1678ad1694b4f88",
}
HELM_URL = "https://get.helm.sh/helm-{version}-linux-{arch}.tar.gz"
MIN_CPUS = 8
MIN_MEMORY = 30 * 1024**3  # 32 GB servers report a little under 32 GiB
MIN_DISK = 200 * 10**9  # D-214: 200 GB free for k3s's data (the customer is asked for 250)
MIN_KERNEL = (5, 15)
# CI's rehearsal runners (lane A's trial 3: 4 vCPU, 15.6 GiB, 103 GB). Sizes only: kernel, ports
# and clock are never relaxed. Accepted only for the rehearsal bundle (`rehearsal_bundle`).
CI_FLOOR = {"cpus": 4, "memory": 14 * 1024**3, "disk": 80 * 10**9}
# The rehearsal bundle's version, as build_bundle.py writes it into the SIGNED manifest. A release
# is always x.y.z (release_inputs.py refuses anything else), so a release never matches it.
REHEARSAL_VERSION = "0.0.0-rehearsal"
PORTS = (80, 443, 6443)
K3S_DATA = Path("/var/lib/rancher")
K3S_BIN = Path("/usr/local/bin/k3s")
HELM_BIN = Path("/usr/local/bin/helm")
SUPPORTX_DIR = Path("/etc/supportx")
CLAMAV = f"{st.RELEASE}-clamav"
CLAMAV_REPLICAS = 1  # one server (values-single-node); the install starts it after `--wait`
TLS_SECRET = "supportx-tls"  # noqa: S105 - a Secret's name
BACKUP_SECRET = "supportx-backup-s3"  # noqa: S105 - a Secret's name
OUR_IMAGES = ("backend", "worker", "web")
FIRST_TENANT = (
    "supportx-install first-tenant --name NAME --slug SLUG --admin-email EMAIL"
    " --admin-first-name FIRST --admin-last-name LAST --org-domain DOMAIN"
)
HOST = re.compile(
    r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$"
)
S3_PATH = re.compile(r"^s3://[a-z0-9][a-z0-9.-]{1,61}[a-z0-9](/[A-Za-z0-9._/-]*)?$")
# Every path (glob) the installer reads from a bundle, declared once: a test checks that the code
# reads nothing else and that deploy/release/stage_bundle.sh stages each one (lane A's trial 4).
BUNDLE_READS = (
    "installer/secrets.sh",
    "installer/sign-in-key.sh",
    "installer/traefik-config.yaml",
    "charts/values-images.yaml",
    "charts/prereqs/index.json",
    "charts/prereqs/*.tgz",
    "charts/supportx-*.tgz",
    "k3s/install.sh",
    "k3s/k3s",
    "k3s/k3s-*",
    "k3s/k3s-airgap-images-*.tar.zst",
    "images/oci/*",
    "images/third-party/oci/*",
)
CHART = re.compile(r"^charts/supportx-[0-9A-Za-z.+-]+\.tgz$")
REF_NAME = "org.opencontainers.image.ref.name"
CONTAINERD_NAME = "io.containerd.image.name"


class BundleChanged(Exception):
    """A bundle file no longer matches the signed manifest (changed after `verify`)."""


@dataclass
class Bundle:
    """The verified bundle: its root and the signed listing {path: (sha256, size)}."""

    root: Path
    listed: dict[str, tuple[str, int]]
    version: str

    def has(self, rel: str) -> bool:  # noqa: D102
        return rel in self.listed

    def under(self, folder: str) -> list[str]:
        """Listed files under `folder/`, sorted."""
        return sorted(p for p in self.listed if p.startswith(folder.rstrip("/") + "/"))

    @contextmanager
    def reader(self, rel: str) -> Iterator[BinaryIO]:
        """The file, hashed as it is read; refused at the end when it isn't the signed one."""
        if rel not in self.listed:
            raise BundleChanged(f"{rel}: not in the signed manifest")
        digest, size = self.listed[rel]
        with (self.root / rel).open("rb") as raw:
            checked = _Hashing(raw)
            yield checked  # type: ignore[misc]  # a BinaryIO-shaped reader
            checked.drain()
        if checked.size != size or checked.hash.hexdigest() != digest:
            raise BundleChanged(f"{rel}: differs from the signed manifest")

    def read(self, rel: str) -> bytes:
        """A small file's bytes, checked."""
        with self.reader(rel) as handle:
            return handle.read()

    def copy(self, rel: str, dest: Path, mode: int) -> None:
        """Copy, hashing as it goes; nothing is left at `dest` unless it matched."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        temp = dest.with_name(f".{dest.name}.partial")
        try:
            with self.reader(rel) as source, temp.open("wb") as out:
                shutil.copyfileobj(source, out, CHUNK)
            temp.chmod(mode)
            temp.replace(dest)
        finally:
            temp.unlink(missing_ok=True)


class _Hashing(io.RawIOBase):
    """A reader that hashes every byte it hands out (and the rest, on `drain`)."""

    def __init__(self, raw: BinaryIO) -> None:
        self.raw, self.hash, self.size = raw, hashlib.sha256(), 0

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:  # noqa: ANN401 - a writable buffer
        data = self.raw.read(len(buffer))
        self.hash.update(data)
        self.size += len(data)
        buffer[: len(data)] = data
        return len(data)

    def read(self, size: int = -1) -> bytes:
        data = self.raw.read(size)
        self.hash.update(data)
        self.size += len(data)
        return data

    def drain(self) -> None:
        """Hash what the caller didn't read, so a short read can't skip the check."""
        while block := self.read(CHUNK):
            del block


def rehearsal_bundle(bundle: Bundle) -> bool:
    """Whether this is the rehearsal bundle: the one gate for every rehearsal-only switch.

    `--preflight-floor ci` and `--licence-mode subscription` both ask it; it reads the version from
    the verified manifest, never a flag or the environment.
    """
    return bundle.version == REHEARSAL_VERSION


def load_bundle(root: Path, keys: list[Path], cosign: str) -> Bundle:
    """The bundle, its signature checked as `verify` does (raises supportx_install.Refused)."""
    import supportx_install as si  # noqa: PLC0415 - supportx_install imports this module

    report = si.Report(bundle=str(root))
    listed = si._trusted_manifest(root, keys, cosign, report)  # noqa: SLF001 - the shared check
    return Bundle(root, listed, report.version or "unknown")


# --- pre-flight -----------------------------------------------------------------------------------


@dataclass
class Host:
    """What the pre-flight reads from the server (a fake in tests)."""

    cpus: Callable[[], int]
    memory: Callable[[], int]
    free_disk: Callable[[Path], int]
    kernel: Callable[[], str]
    port_free: Callable[[int], bool]
    arch: Callable[[], str]
    is_root: Callable[[], bool]


def real_host() -> Host:  # pragma: no cover - the server itself
    """The running server."""

    def memory() -> int:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) * 1024
        return 0

    def free_disk(path: Path) -> int:
        while not path.exists():
            path = path.parent
        return shutil.disk_usage(path).free

    def port_free(port: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("0.0.0.0", port))  # noqa: S104 - a probe, closed at once
            except OSError:
                return False
        return True

    return Host(
        cpus=lambda: os.cpu_count() or 0,
        memory=memory,
        free_disk=free_disk,
        kernel=platform.release,
        port_free=port_free,
        arch=lambda: ARCHES.get(platform.machine(), platform.machine()),
        is_root=lambda: os.geteuid() == 0,
    )


def _kernel(text: str) -> tuple[int, int]:
    found = re.match(r"(\d+)\.(\d+)", text)
    return (int(found[1]), int(found[2])) if found else (0, 0)


def preflight(
    answer: st.Answer, host: Host, run: st.Run, *, k3s_running: bool, ci_floor: bool = False
) -> bool:
    """Every check, each its own step (all are shown, not only the first failure).

    Sizes are always measured and shown against the POC minimums. `ci_floor` (rehearsal bundles
    only, the caller checks) lets a size below them pass down to CI_FLOOR, with a loud warning;
    the kernel, ports and clock are never relaxed.
    """
    ok = True
    gib = 1024**3
    cpus, memory, disk = host.cpus(), host.memory(), host.free_disk(K3S_DATA)
    below = False
    for name, value, real, shown in (
        ("cpu", cpus, MIN_CPUS, f"{cpus} vCPU (at least {MIN_CPUS})"),
        ("memory", memory, MIN_MEMORY, f"{memory / gib:.1f} GiB (at least 30)"),
        ("disk", disk, MIN_DISK, f"{disk / 10**9:.0f} GB free for {K3S_DATA} (at least 200)"),
    ):
        floor = CI_FLOOR[{"cpu": "cpus"}.get(name, name)] if ci_floor else real
        below |= value < real
        ok &= answer.add(name, value >= floor, shown + (" BELOW THE POC MINIMUM" if value < real
                                                        and value >= floor else ""))  # fmt: skip
    kernel = host.kernel()
    ok &= answer.add("kernel", _kernel(kernel) >= MIN_KERNEL, f"{kernel} (at least 5.15)")
    if not k3s_running:  # a re-run finds k3s on 6443 and the gateway on 80/443: its own
        busy = [p for p in PORTS if not host.port_free(p)]
        ok &= answer.add(
            "ports", not busy, "80, 443 and 6443 free" if not busy else f"in use: {busy}"
        )
    code, out = run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"])
    synced = code == 0 and out.strip() == "yes"
    ok &= answer.add(
        "clock", synced, "synchronised" if synced else "not synchronised (enable NTP first)"
    )
    if ci_floor and below and ok:
        answer.add("CI FLOOR", True, "!!! below POC minimums, rehearsal only !!!")
    return bool(ok)


# --- init -----------------------------------------------------------------------------------------


def _install_helm(answer: st.Answer, arch: str, run: st.Run, work: Path) -> bool:
    """Helm at the pinned version, its tarball's SHA-256 checked (online only for now)."""
    code, out = run([str(HELM_BIN), "version", "--short"])
    if code == 0 and out.strip().startswith(HELM_VERSION):
        return answer.add("helm", True, f"{HELM_VERSION} already installed")
    tarball = work / "helm.tar.gz"
    url = HELM_URL.format(version=HELM_VERSION, arch=arch)
    code, out = run(["curl", "-fsSL", "--retry", "3", "-o", str(tarball), url])
    if code != 0:
        return answer.add("helm", False, f"download failed: {st.last_line(out)}")
    if _sha256(tarball) != HELM_SHA256[arch]:
        return answer.add("helm", False, "the download's SHA-256 is not the pinned one: refused")
    with tarfile.open(tarball, "r:gz") as archive:
        member = archive.getmember(f"linux-{arch}/helm")
        source = archive.extractfile(member)
        if source is None:
            return answer.add("helm", False, "the tarball has no helm binary")
        temp = HELM_BIN.with_name(".helm.partial")
        with temp.open("wb") as out_file:
            shutil.copyfileobj(source, out_file, CHUNK)
        temp.chmod(0o755)
        temp.replace(HELM_BIN)
    return answer.add("helm", True, f"{HELM_VERSION} installed")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def _k3s_files(bundle: Bundle, arch: str) -> tuple[str, str, str] | None:
    """The bundle's k3s binary, its system images tarball and install.sh for `arch`."""
    binary = "k3s/k3s" if arch == "amd64" else f"k3s/k3s-{arch}"
    images = f"k3s/k3s-airgap-images-{arch}.tar.zst"
    found = (binary, images, "k3s/install.sh")
    return found if all(bundle.has(p) for p in found) else None


K3S_MANIFESTS = K3S_DATA / "k3s/server/manifests"
TRAEFIK_CONFIG = "traefik-config.yaml"


def _traefik_config(answer: st.Answer, bundle: Bundle) -> bool:
    """k3s's Traefik with the Gateway API provider on, before k3s starts (it applies the folder).

    deployment.md's single-node step, which init skipped: every HTTPRoute was ignored and the
    console's /api calls got Traefik's bare 404 (lane A's trial 18). A different `traefik`
    HelmChartConfig the operator keeps there is never overwritten: merge it (the same doc).
    """
    dest = K3S_MANIFESTS / TRAEFIK_CONFIG
    try:
        wanted = bundle.read(f"installer/{TRAEFIK_CONFIG}")
    except BundleChanged as changed:
        return answer.add("traefik", False, str(changed))
    if dest.exists() and dest.read_bytes() != wanted:
        return answer.add(
            "traefik", False, f"{dest} already holds another configuration: merge the bundle's "
            f'installer/{TRAEFIK_CONFIG} into it (deployment.md, "Bundled Traefik")'
        )  # fmt: skip
    if not dest.exists():
        bundle.copy(f"installer/{TRAEFIK_CONFIG}", dest, 0o600)
    return answer.add("traefik", True, "Gateway API on, TLS 1.2+")


def _install_k3s(answer: st.Answer, bundle: Bundle, arch: str, run: st.Run, work: Path) -> bool:
    files = _k3s_files(bundle, arch)
    if files is None:
        return answer.add("k3s", False, f"this bundle has no k3s for {arch}")
    binary, images, script = files
    try:
        bundle.copy(binary, K3S_BIN, 0o755)
        bundle.copy(images, K3S_DATA / "k3s/agent/images" / Path(images).name, 0o644)
        bundle.copy(script, work / "install.sh", 0o700)
    except BundleChanged as changed:
        return answer.add("k3s", False, str(changed))
    code, out = run(
        ["env", "INSTALL_K3S_SKIP_DOWNLOAD=true",
         "INSTALL_K3S_EXEC=--write-kubeconfig-mode=600", "sh", str(work / "install.sh")]
    )  # fmt: skip
    if code != 0:
        return answer.add("k3s", False, f"install.sh failed: {st.last_line(out)}")
    for _ in range(60):
        code, out = run(["kubectl", "get", "nodes", "--no-headers"])
        if code == 0 and " Ready" in out:
            return answer.add("k3s", True, "running, node Ready")
        run(["sleep", "5"])
    return answer.add("k3s", False, "the node did not become Ready in 5 minutes")


def our_image_names(bundle: Bundle) -> dict[str, str]:
    """{ref name in the OCI layout: repo@digest the chart pins}, from values-images.yaml."""
    pinned = json.loads(bundle.read("charts/values-images.yaml"))["images"]
    return {
        f"supportx-onprem-{key}": f"{pinned[key]['repository']}@{pinned[key]['digest']}"
        for key in OUR_IMAGES
    }


def image_archive(bundle: Bundle, folder: str, dest: Path, names: dict[str, str] | None) -> None:
    """A tar of the OCI layout under `folder`, every file hashed as it goes in.

    `names` renames our images (their tag → the digest name the chart pins, as containerd's
    import reads `io.containerd.image.name`); index.json goes in last, so a file refused midway
    leaves an archive with no index, which imports nothing.
    """
    index = json.loads(bundle.read(f"{folder}/index.json"))
    if names is not None:
        wanted = set(names)
        for entry in index["manifests"]:
            tag = entry.get("annotations", {}).get(REF_NAME, "")
            if tag in names:
                ref = names[tag]
                if not ref.endswith("@" + entry["digest"]):
                    raise BundleChanged(f"{tag}: the layout's digest is not the pinned one")
                entry["annotations"] = {REF_NAME: ref, CONTAINERD_NAME: ref}
                wanted.discard(tag)
        if wanted:
            raise BundleChanged(f"not in the bundle's images: {sorted(wanted)}")
    with tarfile.open(dest, "w") as archive:
        for rel in bundle.under(folder):
            name = rel[len(folder) + 1 :]
            if name == "index.json":
                continue
            info = tarfile.TarInfo(name)
            info.size = bundle.listed[rel][1]
            with bundle.reader(rel) as source:
                archive.addfile(info, source)
        body = json.dumps(index).encode()
        info = tarfile.TarInfo("index.json")
        info.size = len(body)
        archive.addfile(info, io.BytesIO(body))


def _import_images(answer: st.Answer, bundle: Bundle, arch: str, run: st.Run, work: Path) -> bool:
    """Our images and every third-party image, from the bundle, online or not.

    The third-party ones are in the bundle by the lock's digests anyway (WP-014c S3), and named
    by their pinned digest references: importing them makes an online install independent of
    the public registries' rate limits too (lane A's trial 18: Docker Hub needed three tries).
    Every file is hashed against the signed manifest as it goes in, as for our own.
    """
    sets: list[tuple[str, str, dict[str, str] | None]] = [
        ("our images", "images/oci", our_image_names(bundle)),
        ("third-party images", "images/third-party/oci", None),
    ]
    for label, folder, names in sets:
        archive = work / f"{folder.replace('/', '-')}.tar"
        try:
            image_archive(bundle, folder, archive, names)
        except (BundleChanged, KeyError, ValueError) as error:
            return answer.add(label, False, str(error)[:300])
        command = ["k3s", "ctr", "-n", "k8s.io", "images", "import"]
        if names is None:
            command += ["--platform", f"linux/{arch}"]
        code, out = run([*command, str(archive)])
        archive.unlink(missing_ok=True)
        if code != 0:
            return answer.add(label, False, f"import failed: {st.last_line(out)}")
        answer.add(label, True, "imported into k3s")
    return True


# The Secrets script and every script it runs beside itself (`$(dirname "$0")/…`): all are in the
# bundle's installer/ folder (release.yml) and copied together (lane A's trial 4).
SECRET_SCRIPTS = ("secrets.sh", "sign-in-key.sh")


def _secrets(answer: st.Answer, bundle: Bundle, run: st.Run, work: Path) -> bool:
    missing = [s for s in SECRET_SCRIPTS if not bundle.has(f"installer/{s}")]
    if missing:
        return answer.add("secrets", False, f"this bundle has no installer/{', '.join(missing)}")
    try:
        for script in SECRET_SCRIPTS:
            bundle.copy(f"installer/{script}", work / script, 0o700)
    except BundleChanged as changed:
        return answer.add("secrets", False, str(changed))
    code, out = run(["bash", str(work / "secrets.sh"), st.NAMESPACE])
    # secrets.sh prints only which Secrets and keys it created, never a value.
    return answer.add("secrets", code == 0, "created once, never shown" if code == 0
                      else f"failed: {st.last_line(out)}")  # fmt: skip


def _secret_exists(run: st.Run, name: str) -> bool:
    code, _ = run(["kubectl", "-n", st.NAMESPACE, "get", "secret", name, "-o", "name"])
    return code == 0


def _tls(answer: st.Answer, args: argparse.Namespace, run: st.Run) -> str | None:
    """The TLS Secret: the customer's pair, or a CA and certificate made here (POC)."""
    if _secret_exists(run, TLS_SECRET):
        answer.add("tls", True, f"{TLS_SECRET} already there, left as it is")
        return None
    if args.tls_cert:
        cert, key = Path(args.tls_cert), Path(args.tls_key)
        ca = None
    else:
        folder = SUPPORTX_DIR / "tls"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        ca, ca_key = folder / "ca.crt", folder / "ca.key"
        cert, key = folder / "server.crt", folder / "server.key"
        days = "825"
        steps = [
            # A CA that can vouch for this one name only (nameConstraints), as long as the
            # certificate (lane A's pre-review): trusting it in a browser never trusts more.
            ["openssl", "req", "-x509", "-newkey", "rsa:3072", "-nodes", "-days", days,
             "-subj", "/CN=SupportX POC CA", "-keyout", str(ca_key), "-out", str(ca),
             "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
             "-addext", "keyUsage=critical,keyCertSign,cRLSign",
             "-addext", f"nameConstraints=critical,permitted;DNS:{args.host}"],
            ["openssl", "req", "-newkey", "rsa:3072", "-nodes", "-subj", f"/CN={args.host}",
             "-keyout", str(key), "-out", str(folder / "server.csr")],
        ]  # fmt: skip
        ext = folder / "server.ext"
        ext.write_text(
            f"subjectAltName=DNS:{args.host}\nextendedKeyUsage=serverAuth\n", encoding="utf-8"
        )
        steps.append(
            ["openssl", "x509", "-req", "-in", str(folder / "server.csr"), "-CA", str(ca),
             "-CAkey", str(ca_key), "-CAcreateserial", "-days", days, "-extfile", str(ext),
             "-out", str(cert)]
        )  # fmt: skip
        for command in steps:
            code, out = run(command)
            if code != 0:
                answer.add("tls", False, f"openssl failed: {st.last_line(out)}")
                return None
        key.chmod(0o600)
        # The CA's key signs nothing else: deleted now, so it can't be used later. A renewal
        # runs init's TLS step again (a new CA, trusted again; deployment.md).
        ca_key.unlink(missing_ok=True)
    code, out = run(
        ["kubectl", "-n", st.NAMESPACE, "create", "secret", "tls", TLS_SECRET,
         f"--cert={cert}", f"--key={key}"]
    )  # fmt: skip
    if code != 0:
        answer.add("tls", False, f"failed: {st.last_line(out)}")
        return None
    where = f"; browsers must trust {ca}" if ca else ""
    answer.add("tls", True, f"{TLS_SECRET} for {args.host}{where}")
    return str(ca) if ca else None


def _backup(answer: st.Answer, args: argparse.Namespace, run: st.Run) -> dict[str, str] | None:
    """The backup target's own keys as a Secret; `--backup-local` keeps them on this server."""
    if args.backup_local:
        answer.add(
            "backup target",
            True,
            "WARNING: this release's own storage, on this server: backups do not survive "
            "losing the server. Use your S3-compatible storage before any real data.",
        )
        return {}
    if not _secret_exists(run, BACKUP_SECRET):
        # From the operator's file: the keys never appear on a command line (`ps` shows those).
        code, out = run(
            ["kubectl", "-n", st.NAMESPACE, "create", "secret", "generic", BACKUP_SECRET,
             f"--from-env-file={args.backup_keys_file}"]
        )  # fmt: skip
        if code != 0:
            answer.add("backup target", False, f"failed: {st.last_line(out)}")
            return None
    answer.add("backup target", True, f"{args.backup_destination} at {args.backup_endpoint}")
    return {"destination": args.backup_destination, "endpoint": args.backup_endpoint,
            "secret": BACKUP_SECRET}  # fmt: skip


def _flags(answer: st.Answer, args: argparse.Namespace) -> bool:  # noqa: PLR0911 - one refusal each
    """Refuse a bad command line before anything happens."""
    if not HOST.fullmatch(args.host or ""):
        answer.refuse("flags", "--host must be a DNS name, e.g. supportx.bank.example")
        return False
    if bool(args.tls_cert) != bool(args.tls_key) or bool(args.tls_cert) == args.self_signed:
        answer.refuse("flags", "give --tls-cert and --tls-key, or --self-signed")
        return False
    remote = (args.backup_destination, args.backup_endpoint, args.backup_keys_file)
    if args.backup_local == any(remote) or (not args.backup_local and not all(remote)):
        answer.refuse(
            "flags",
            "give --backup-destination, --backup-endpoint and --backup-keys-file, "
            "or --backup-local (backups on this server only)",
        )
        return False
    if args.backup_destination and not S3_PATH.fullmatch(args.backup_destination):
        answer.refuse("flags", "--backup-destination must look like s3://bucket/path")
        return False
    if args.backup_endpoint and not args.backup_endpoint.startswith("https://"):
        answer.refuse("flags", "--backup-endpoint must be an https:// address")
        return False
    for path in (args.tls_cert, args.tls_key, args.backup_keys_file):
        if path and not Path(path).is_file():
            answer.refuse("flags", f"{path}: not a file")
            return False
    return True


def init(args: argparse.Namespace, host: Host, run: st.Run) -> st.Answer:  # noqa: C901, PLR0911 - one exit per step
    """`supportx-install init`."""
    import supportx_install as si  # noqa: PLC0415 - supportx_install imports this module

    answer = st.Answer("init")
    if not host.is_root():
        return answer.refuse("root", "run as root (sudo)")
    if not _flags(answer, args):
        return answer
    if args.mode == "offline":
        return answer.refuse("mode", "offline installs come after the POC (helm in the bundle)")
    arch = host.arch()
    try:
        bundle = load_bundle(Path(args.bundle), si._keys(args.key), args.cosign)  # noqa: SLF001
    except si.Refused as refused:
        return answer.refuse("bundle", refused.problem.line())
    answer.add("bundle", True, f"SupportX {bundle.version}, signature verified")
    ci_floor = args.preflight_floor == "ci"
    if ci_floor and not rehearsal_bundle(bundle):
        return answer.refuse("preflight floor", "ci is for the rehearsal bundle only")
    code, _ = run(["systemctl", "is-active", "--quiet", "k3s"])
    if not preflight(answer, host, run, k3s_running=code == 0, ci_floor=ci_floor):
        answer.refused = True
        return answer
    with tempfile.TemporaryDirectory(prefix="supportx-init-") as temp:
        work = Path(temp)
        done = (
            _install_helm(answer, arch, run, work)
            and _traefik_config(answer, bundle)
            and _install_k3s(answer, bundle, arch, run, work)
            and _import_images(answer, bundle, arch, run, work)
        )
        if not done:
            return answer
        run(["kubectl", "create", "namespace", st.NAMESPACE])  # already there: fine
        if not _secrets(answer, bundle, run, work):
            return answer
    ca = _tls(answer, args, run)
    if not answer.ok:
        return answer
    backup = _backup(answer, args, run)
    if backup is None:
        return answer
    st.write_state({
        "version": bundle.version, "arch": arch, "mode": args.mode, "host": args.host,
        "bundle": str(Path(args.bundle).resolve()), "keys": [str(Path(k).resolve()) for k in
        si._keys(args.key)], "cosign": args.cosign, "ca": ca, "backup": backup,  # noqa: SLF001
    })  # fmt: skip
    answer.next = ["supportx-install up"]
    return answer


# --- up -------------------------------------------------------------------------------------------


def _prereqs(answer: st.Answer, bundle: Bundle, run: st.Run, work: Path) -> bool:
    try:
        entries = json.loads(bundle.read("charts/prereqs/index.json"))
    except (BundleChanged, ValueError) as error:
        return answer.add("prerequisites", False, str(error)[:300])
    for entry in entries:
        chart = work / entry["chart"]
        try:
            bundle.copy(f"charts/prereqs/{entry['chart']}", chart, 0o600)
        except BundleChanged as changed:
            return answer.add(entry["release"], False, str(changed))
        sets: list[str] = []
        for key, value in entry.get("values", {}).items():
            sets += ["--set-json", f"{key}={json.dumps(value)}"]
        code, out = run(
            [str(HELM_BIN), "upgrade", "--install", entry["release"], str(chart),
             "--namespace", entry["namespace"], "--create-namespace", "--wait",
             "--timeout", "10m", *sets]
        )  # fmt: skip
        if code != 0:
            return answer.add(entry["release"], False, f"helm failed: {st.last_line(out)}")
        answer.add(entry["release"], True, "installed")
    return True


def _chart_values(bundle: Bundle, chart: Path, work: Path) -> list[Path]:
    """values-single-node.yaml and values-poc.yaml (when the chart has it), from the package."""
    found: list[Path] = []
    with tarfile.open(chart, "r:gz") as archive:
        for name in ("values-single-node.yaml", "values-poc.yaml"):
            try:
                member = archive.getmember(f"supportx/{name}")
            except KeyError:
                continue
            source = archive.extractfile(member)
            if source is None:
                continue
            path = work / name
            path.write_bytes(source.read())
            found.append(path)
    images = work / "values-images.yaml"
    images.write_bytes(bundle.read("charts/values-images.yaml"))
    return [*found, images]


def site_values(state: dict[str, Any], *, licence_mode: str) -> dict[str, Any]:
    """The site's values: its address, certificate, licence provider and backup target."""
    host = state["host"]
    values: dict[str, Any] = {
        "publicUrl": f"https://{host}",
        "routing": {"hostnames": [host], "tls": {"secretName": TLS_SECRET}},
        "app": {"entitlementProvider": licence_mode},
    }
    backup = state.get("backup") or {}
    if backup:
        values["postgresql"] = {"cnpg": {"backup": {
            "enabled": True, "destinationPath": backup["destination"],
            "endpointURL": backup["endpoint"], "credentialsSecret": backup["secret"],
        }}}  # fmt: skip
    return values


def _rollouts(answer: st.Answer, run: st.Run) -> bool:
    """Each Deployment and StatefulSet in turn (ClamAV apart); a failure names the rollout."""
    code, out = run(["kubectl", "-n", st.NAMESPACE, "get", "deploy,statefulset", "-o", "name"])
    if code != 0:
        return answer.add("rollouts", False, f"cannot list them: {st.last_line(out)}")
    names = [n.strip() for n in out.splitlines() if n.strip() and "clamav" not in n]
    for name in names:
        code, out = run(["kubectl", "-n", st.NAMESPACE, "rollout", "status", name, "--timeout=10m"])
        if code != 0:
            return answer.add(name, False, f"not ready in 10 minutes: {st.last_line(out)}")
    return answer.add("rollouts", True, f"{len(names)} ready")


def _routes(answer: st.Answer, run: st.Run, host: str, port: int) -> bool:
    """The address users open answers through the gateway, from this server (lane A's trial 18).

    /api/v1/health must be 200 and /api/v1/auth/me must be the API's own answer (200, or 401
    with its problem body), never a bare 404: a console that never signs in must fail `up`.
    """
    base = f"https://{host}:{port}" if port != 443 else f"https://{host}"  # noqa: PLR2004
    resolve = f"{host}:{port}:127.0.0.1"
    for path, ok in (("/api/v1/health", {"200"}), ("/api/v1/auth/me", {"200", "401"})):
        code, out = run(["curl", "-sk", "--max-time", "20", "--resolve", resolve, "-o", "/dev/null",
                         "-w", "%{http_code} %{content_type}", base + path])  # fmt: skip
        status, _, kind = out.strip().partition(" ")
        if code != 0 or status not in ok or "json" not in kind:
            return answer.add(
                "routes", False, f"{base}{path} answered {status or 'nothing'} {kind}: the gateway "
                'does not reach the API (deployment.md, "Bundled Traefik"; support-bundle)'
            )  # fmt: skip
    return answer.add("routes", True, f"{base}: the console's API answers")


LICENCE_SEAL = f"{st.RELEASE}-licence-seal"
FIRST_CHECK_WAIT = 300  # seconds; the worker checks every 30 s until activated (#903)


def _first_licence_check(answer: st.Answer, run: st.Run) -> bool:
    """Wait (bounded) until the licence worker's first check after activation sealed last-seen.

    A licence imported before it would be refused (`activation_not_checked_yet`, the safety net):
    the operator should never meet that. Reads only whether the seal's field exists, never it.
    """
    query = ["kubectl", "-n", st.NAMESPACE, "get", "secret", LICENCE_SEAL,
             "-o", "jsonpath={.data.last_seen}"]  # fmt: skip
    for _ in range(FIRST_CHECK_WAIT // 10):
        code, out = run(query)
        if code == 0 and out.strip():
            return answer.add(
                # True on a first install and on a licensed re-run alike: up reads no licence state.
                "licence worker",
                True,
                "checked the installation: a licence can be imported (an imported licence is kept)",
            )
        run(["sleep", "10"])
    return answer.add(
        "licence worker",
        False,
        f"has not checked the installation in {FIRST_CHECK_WAIT // 60} minutes: see "
        f"`kubectl -n {st.NAMESPACE} logs deploy/{st.RELEASE}-licence-worker`, or run "
        "`supportx-install support-bundle` and send it to Extravis",
    )


PENDING_RECOVERY = {
    # A helm operation interrupted (Ctrl-C, a lost session, a timeout). Helm refuses another one
    # until the release leaves this state; the runbook has the same lines ("If something goes
    # wrong").
    "pending-install": (
        f"helm uninstall {st.RELEASE} -n {st.NAMESPACE} --wait, then supportx-install up. "
        "This is safe only because the first install never finished: no tenant and no data "
        "exist yet, and the licence key and the generated secrets are kept. If this server "
        "ever finished an install, do not uninstall: stop and send "
        "`supportx-install support-bundle --out support.tar.gz` to Extravis"
    ),
    "pending-upgrade": (
        f"helm rollback {st.RELEASE} -n {st.NAMESPACE} --wait, then supportx-install up"
    ),
    "pending-rollback": (
        f"helm rollback {st.RELEASE} -n {st.NAMESPACE} --wait, then supportx-install up"
    ),
}


def _release_state(answer: st.Answer, run: st.Run) -> str | None:
    """The release's helm status ("" for none yet); None after refusing an interrupted one."""
    code, out = run([str(HELM_BIN), "status", st.RELEASE, "-n", st.NAMESPACE, "-o", "json"])
    if code != 0:
        return ""  # no release yet: a first install
    try:
        status = str(json.loads(out)["info"]["status"])
    except (ValueError, KeyError, TypeError):
        return "unknown"  # helm answers its own refusal on the upgrade itself
    recovery = PENDING_RECOVERY.get(status)
    if recovery is not None:
        answer.refuse("release", f"an earlier helm operation was interrupted ({status}): "
                      f"run {recovery}")  # fmt: skip
        return None
    return status


ACTIVATION_JOB = f"{st.RELEASE}-licence-activate"
REBIND_NEEDED = (
    "the installation's licence key is missing while its record is still there (a restored "
    "database or a deleted key Secret). That needs a deliberate rebind, never an automatic one: "
    "first send `supportx-install support-bundle --out support.tar.gz` to Extravis; then, as "
    "Extravis directs, `supportx-install up --rebind-licence`, a new `supportx-install "
    "activation-request`, and import the licence Extravis re-issues (the installation is "
    'read-only until then; deployment.md, "After a lost keystore (rebind)")'
)

SUPPORT = "send `supportx-install support-bundle --out support.tar.gz` to Extravis"
# The activation hook's refusal codes an operator can meet, one line each (lane C's #913 note).
ACTIVATION_REFUSED = {
    "rebind_needed": REBIND_NEEDED,
    "rebind_key_present": (
        "--rebind-licence refused: the installation's licence key is still there, so there is "
        "nothing to rebind (a key that is there is never replaced). Run `supportx-install up` "
        "without it"
    ),
    "key_mismatch": (
        "the licence key Secret holds a key that does not match this installation's record "
        f"(another installation's key, or a half-done rebind): don't change anything; {SUPPORT}"
    ),
    "key_corrupt": (
        "the licence key Secret's field holds something that is not a valid key (a hand edit or "
        f"a damaged backup): don't delete or change it, and don't rebind; {SUPPORT}"
    ),
    "cluster_unverified": (
        "the licence activation could not read this cluster's identity (kube-system), so it "
        "binds nothing: run `supportx-install up` again in a minute; if it repeats, " + SUPPORT
    ),
    "not_initialised": (
        "--rebind-licence refused: this installation was never activated. Run "
        "`supportx-install up` without it"
    ),
}


def _activation_refusal(run: st.Run, since: datetime) -> str | None:
    """The activation refusal code of this run's hook Job when it failed (kept), else None.

    Only a Job created since this run's helm call counts (lane C's #913 note b): one kept from an
    earlier failed `up` would otherwise name a refusal for a run whose helm failed before its
    hook ran, hiding helm's own error. The kept Job itself is left for the support bundle.
    """
    code, out = run(["kubectl", "-n", st.NAMESPACE, "get", "job", ACTIVATION_JOB,
                     "-o", "jsonpath={.metadata.creationTimestamp}"])  # fmt: skip
    if code != 0:
        return None
    try:  # RFC 3339 in UTC, to the second
        created = datetime.fromisoformat(out.strip().replace("Z", "+00:00"))  # noqa: FURB162 - 3.9 reads no "Z"
    except ValueError:
        return None
    if created < since:
        return None
    code, out = run(["kubectl", "-n", st.NAMESPACE, "logs", f"job/{ACTIVATION_JOB}",
                     "--tail=20"])  # fmt: skip
    if code != 0:
        return None
    for line in reversed(out.splitlines()):
        try:
            found = json.loads(line)
        except ValueError:
            continue
        if isinstance(found, dict) and isinstance(found.get("error"), str):
            return str(found["error"])
    return None


REPLICAS_ONLY: dict[str, dict[str, dict[str, object]]] = {"f:spec": {"f:replicas": {}}}


def _replicas_to_helm(answer: st.Answer, run: st.Run) -> bool:
    """Give ClamAV's replicas back to helm before the upgrade, after `up` scaled it with kubectl.

    `up` starts ClamAV with `kubectl scale` (no second helm revision), which makes kubectl's field
    manager own `.spec.replicas`; helm's server-side apply would then refuse the next upgrade.
    Only an entry that owns exactly that one field is removed, so no other field changes hands
    and no conflict is forced; anything else is refused by name.
    """
    code, out = run(["kubectl", "-n", st.NAMESPACE, "get", "statefulset", CLAMAV,
                     "--show-managed-fields", "-o", "json"])  # fmt: skip
    if code != 0:
        return True  # no ClamAV yet: a first install
    try:
        entries = json.loads(out)["metadata"].get("managedFields") or []
    except (ValueError, KeyError, TypeError, AttributeError):
        return answer.add("clamav replicas", False, "could not read its field owners")
    others = [(i, e) for i, e in enumerate(entries) if e.get("manager") != "helm"
              and "f:replicas" in ((e.get("fieldsV1") or {}).get("f:spec") or {})]  # fmt: skip
    if not others:
        return True
    if any(e.get("fieldsV1") != REPLICAS_ONLY for _, e in others):
        names = ", ".join(sorted({str(e.get("manager")) for _, e in others}))
        return answer.add("clamav replicas", False, f"also changed by {names}: ask Extravis")
    patch: list[dict[str, object]] = []
    for i, entry in sorted(others, reverse=True):  # highest index first: the others keep theirs
        patch += [{"op": "test", "path": f"/metadata/managedFields/{i}/manager",
                   "value": entry.get("manager")},
                  {"op": "remove", "path": f"/metadata/managedFields/{i}"}]  # fmt: skip
    code, out = run(["kubectl", "-n", st.NAMESPACE, "patch", "statefulset", CLAMAV,
                     "--type=json", "-p", json.dumps(patch)])  # fmt: skip
    names = ", ".join(sorted({str(e.get("manager")) for _, e in others}))
    return answer.add("clamav replicas", code == 0, f"back to helm for the upgrade (was {names}'s)"
                      if code == 0 else f"failed: {st.last_line(out)}")  # fmt: skip


def up(args: argparse.Namespace, host: Host, run: st.Run) -> st.Answer:  # noqa: C901, PLR0911, PLR0912, PLR0915 - one exit per step, in order
    """`supportx-install up`."""
    import supportx_install as si  # noqa: PLC0415 - supportx_install imports this module

    answer = st.Answer("up")
    if not host.is_root():
        return answer.refuse("root", "run as root (sudo)")
    state = st.read_state()
    if state is None:
        return answer.refuse("state", "run `supportx-install init` first")
    for extra in args.values or []:
        if not Path(extra).is_file():
            return answer.refuse("flags", f"{extra}: not a file")
    keys = state.get("keys")
    try:
        bundle = load_bundle(
            Path(str(state["bundle"])),
            [Path(str(k)) for k in keys] if isinstance(keys, list) else [],
            str(state["cosign"]),
        )
    except si.Refused as refused:
        return answer.refuse("bundle", refused.problem.line())
    charts = [p for p in bundle.listed if CHART.fullmatch(p)]
    if len(charts) != 1:
        return answer.refuse("bundle", "expected one charts/supportx-*.tgz")
    if args.licence_mode == "subscription" and not rehearsal_bundle(bundle):
        return answer.refuse("licence mode", "subscription is for the rehearsal bundle only")
    if state.get("licence_mode") != args.licence_mode:
        # first-tenant reads it: the rehearsal plan only after this gate (one gate, the bundle).
        st.write_state({**state, "licence_mode": args.licence_mode})
    if args.licence_mode == "subscription":
        answer.add(
            "licence mode",
            True,
            "subscription (CI and dev images only: a release image always reads its licence file)",
        )
    with tempfile.TemporaryDirectory(prefix="supportx-up-") as temp:
        work = Path(temp)
        if not _prereqs(answer, bundle, run, work):
            return answer
        chart = work / "supportx.tgz"
        try:
            bundle.copy(charts[0], chart, 0o600)
            values = _chart_values(bundle, chart, work)
        except (BundleChanged, tarfile.TarError) as changed:
            answer.add("supportx", False, str(changed)[:300])
            return answer
        site = work / "values-site.yaml"  # JSON is YAML
        site.write_text(json.dumps(site_values(state, licence_mode=args.licence_mode)))
        files = [*values, site, *(Path(v) for v in args.values or [])]
        command = [str(HELM_BIN), "upgrade", "--install", st.RELEASE, str(chart),
                   "--namespace", st.NAMESPACE, "--timeout", "30m"]  # fmt: skip
        for path in files:
            command += ["-f", str(path)]
        # #869's proven order (lane A's trial 8): with no ClamAV pod, `--wait` lets the
        # post-install hooks (sign-in addresses, licence activation) run only once the database
        # and Keycloak are up; without it they ran at once and failed. ClamAV is scaled back after,
        # so it never blocks the install (it waits for signatures, by design).
        status = _release_state(answer, run)
        if status is None or not _replicas_to_helm(answer, run):
            return answer
        # onUpgrade=init on this call only: a re-run after an `up` that stopped before the
        # activation hook finished resumes it. init never replaces a key (it reads one that is
        # there and finishes or confirms the record), so on a finished install it changes nothing;
        # with a record but no key it refuses (rebind_needed, lane C's #913 review).
        # --rebind-licence: the operator's deliberate choice after a lost key, as Extravis directs.
        activation = "rebind" if getattr(args, "rebind_licence", False) else "init"
        first = (
            ["--set", f"licence.activation.onUpgrade={activation}"]
            if (args.licence_mode == "licence_file")
            else []
        )
        # The cluster's clock is this server's: a Job created by this run's hook is never older.
        since = datetime.now(timezone.utc).replace(microsecond=0)  # noqa: UP017 - runs on 3.9
        code, out = run([*command, *first, "--set", f"clamav.replicas={0}", "--wait"])
        declined = _activation_refusal(run, since) if code != 0 and first else None
        if declined is not None:
            other = f"the licence activation refused ({declined}; deployment.md lists the codes): "
            answer.add("licence key", False, ACTIVATION_REFUSED.get(declined, other + SUPPORT))
            return answer
        if not answer.add("supportx", code == 0, "installed" if code == 0
                          else f"helm failed: {st.last_line(out)}"):  # fmt: skip
            return answer
        # ClamAV is started by `kubectl scale`, not waited on. Not a second helm upgrade: each
        # revision rolls the API pods (they wait on that revision's migrate Job), and on CI's
        # floor that extra roll missed its deadline (rehearsal 49016257949, 12-12). The scale
        # makes kubectl own .spec.replicas; the next `up` hands only that back first
        # (_replicas_to_helm), so a re-run never meets helm's server-side apply conflict.
        code, out = run(["kubectl", "-n", st.NAMESPACE, "scale", f"statefulset/{CLAMAV}",
                         f"--replicas={CLAMAV_REPLICAS}"])  # fmt: skip
        started = f"{CLAMAV_REPLICAS} copy" + (
            " again (stopped during the upgrade, as on every re-run)" if status else ""
        )
        if not answer.add("clamav started", code == 0, started if code == 0
                          else f"failed: {st.last_line(out)}"):  # fmt: skip
            return answer
    if not _rollouts(answer, run):
        return answer
    if not _routes(answer, run, str(state["host"]), int(str(state.get("https_port", 443)))):
        return answer
    if args.licence_mode == "licence_file" and not _first_licence_check(answer, run):
        return answer
    offline = state.get("mode") == "offline"
    answer.add(
        "clamav",
        True,
        "waiting for virus signatures: scanning is off and uploads wait as 'scanning' until then"
        if offline
        else "fetching its virus signatures online (freshclam); uploads scan once it is ready",
    )
    # A re-run on a licensed server prints these too: up reads no licence state, so each line says
    # when it applies.
    answer.next = [
        (
            "supportx-install activation-request --out activation-request.json"
            "   (no licence yet: send it to Extravis; you get a signed licence back)"
        ),
        "supportx-install import-licence licence.json   (no licence yet, or a renewal)",
        f"{FIRST_TENANT}   (no tenant yet)",
    ]
    if offline:
        answer.next.append("supportx-install signatures --dir <folder with ClamAV's databases>")
    return answer


# --- the command line -----------------------------------------------------------------------------


def register(commands: Any) -> None:  # noqa: ANN401 - argparse's private subparsers type
    """Add `init` and `up` to supportx-install's subcommands."""
    import supportx_install as si  # noqa: PLC0415 - supportx_install imports this module

    first = commands.add_parser("init", help="Prepare this server: k3s, images, secrets, TLS")
    first.add_argument("--bundle", required=True, type=Path)
    first.add_argument("--key", action="append", help=f"cosign public key (or {si.KEY_ENV})")
    first.add_argument("--cosign", default=os.environ.get(si.COSIGN_ENV, "cosign"))
    first.add_argument("--host", required=True, help="the address users open, a DNS name")
    first.add_argument("--tls-cert", help="the certificate (PEM, full chain) for --host")
    first.add_argument("--tls-key", help="its private key (PEM)")
    first.add_argument("--self-signed", action="store_true", help="make a POC CA and certificate")
    first.add_argument("--backup-destination", help="s3://bucket/path, OFF this server")
    first.add_argument("--backup-endpoint", help="the S3-compatible endpoint, https://")
    first.add_argument(
        "--backup-keys-file", help="ACCESS_KEY_ID=… and ACCESS_SECRET_KEY=… lines (0600)"
    )
    first.add_argument("--backup-local", action="store_true", help="backups on this server only")
    first.add_argument("--mode", choices=("online", "offline"), default="online")
    first.add_argument(
        "--preflight-floor",
        choices=("poc", "ci"),
        default="poc",
        help="ci: CI's smaller runners, for the rehearsal bundle only (sizes only)",
    )
    first.add_argument("--json", action="store_true")
    then = commands.add_parser("up", help="Install or upgrade SupportX on this server")
    then.add_argument("--values", action="append", help="another values file (repeatable)")
    then.add_argument(
        "--licence-mode",
        choices=("licence_file", "subscription"),
        default="licence_file",
        help="subscription: the rehearsal bundle only; a release image always reads its licence",
    )
    then.add_argument(
        "--rebind-licence",
        action="store_true",
        help="only after a lost licence key, as Extravis directs: a new key, the same installation",
    )
    then.add_argument("--json", action="store_true")


def run_command(args: argparse.Namespace) -> int:
    """Run `init` or `up`; the exit status."""
    command = init if args.command == "init" else up
    return command(args, real_host(), st.runner()).print(args.json)
