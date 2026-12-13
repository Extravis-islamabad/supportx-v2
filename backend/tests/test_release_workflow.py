"""The release workflow keeps its supply-chain rules (WP-014c S2; lane C's and the coordinator's).

`.github/workflows/release.yml` builds images that hold the private licence core and signs them
with the release key. These tests fail on any change that would:
- run it from anything but a manual dispatch, or cancel a running release;
- reach a secret outside the one job and step it belongs to, or print it (`set -x`);
- share a cache (a pull request can read main's Actions caches) or upload an artifact (this
  repository is public), or make a GitHub release, a tag or a provenance attestation;
- use an action not pinned by full commit SHA, or ask for `id-token: write`;
- put `${{ }}` inside a script (inputs reach scripts through env only);
- push, tag or sign without checking first that the packages are private;
- sign without `--tlog-upload=false` (the signatures never reach a public log);
- run a container image that is not pinned by digest, unless it is the image this run just built.
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
LOCAL_ACTIONS = ("setup-backend", "setup-frontend", "generated")
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
# `secrets.sh` is a file the bundle carries (deploy/scripts/secrets.sh), not a secret.
SECRETS = re.compile(r"secrets\.(?!sh\b)(\w+)")
SECRET_HOME = {
    "LICENCE_CORE_TOKEN": "build",
    "COSIGN_PRIVATE_KEY": "sign",
    "COSIGN_PASSWORD": "sign",
}
ENVIRONMENTS = {"build": "licence-build", "manifest": None, "sign": "release"}
PUSHES = (
    "docker push",
    "oras push",
    "oras tag",
    "imagetools create",
    "cosign sign ",
    "cosign attest",
)
FORBIDDEN = (
    "actions/cache",
    "upload-artifact",
    "cache-to",
    "cache-from",
    "type=gha",
    "gh release create",
    "gh release upload",
    "gh release edit",
    "git tag",
    "git push",
    "--provenance=true",
    "id-token",
    "set -x",
    "--tlog-upload=true",
)


def _code() -> str:
    """The workflow without its comment lines (the header names what it forbids)."""
    lines = WORKFLOW.read_text(encoding="utf-8").splitlines()
    return "\n".join(line for line in lines if not line.lstrip().startswith("#"))


def _load() -> dict[Any, Any]:  # PyYAML reads the key `on` as True
    data: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return data


def _steps() -> list[tuple[str, dict[str, Any]]]:
    return [(job_id, step) for job_id, job in _load()["jobs"].items() for step in job["steps"]]


def test_only_a_manual_dispatch_starts_it() -> None:
    # PyYAML reads the bare key `on` as True.
    assert set(_load()[True]) == {"workflow_dispatch"}


def test_one_run_at_a_time_and_never_cancelled() -> None:
    assert _load()["concurrency"] == {"group": "release", "cancel-in-progress": False}


def test_no_permission_by_default_and_never_an_id_token() -> None:
    data = _load()
    assert data["permissions"] == {}
    for job in data["jobs"].values():
        assert set(job["permissions"]) <= {"contents", "packages"}
        assert job["permissions"]["contents"] == "read"


def test_each_job_has_its_environment_and_starts_with_the_main_only_check() -> None:
    jobs = _load()["jobs"]
    assert set(jobs) == set(ENVIRONMENTS)
    for job_id, job in jobs.items():
        assert job.get("environment") == ENVIRONMENTS[job_id]
        first = job["steps"][0]
        assert first["name"].startswith("Main only")
        assert '"$GITHUB_REF" != "refs/heads/main"' in first["run"]
        assert "exit 1" in first["run"]


@pytest.mark.parametrize("text", FORBIDDEN)
def test_nothing_forbidden_appears(text: str) -> None:
    assert text not in _code()


def test_every_action_is_pinned_by_commit_sha() -> None:
    used = [step["uses"] for _, step in _steps() if "uses" in step]
    for action in LOCAL_ACTIONS:
        local = yaml.safe_load((ROOT / ".github" / "actions" / action / "action.yml").read_text())
        used += [step["uses"] for step in local["runs"]["steps"] if "uses" in step]
    for ref in used:
        if ref.startswith("./"):
            assert ref.removeprefix("./.github/actions/") in LOCAL_ACTIONS, ref
        else:
            assert PINNED.fullmatch(ref), f"{ref} is not pinned by full commit SHA"


def test_the_shared_setup_runs_with_its_cache_off() -> None:
    for _, step in _steps():
        if step.get("uses") in (
            "./.github/actions/setup-backend",
            "./.github/actions/setup-frontend",
        ):
            assert step["with"]["cache"] == "false"


def test_each_secret_is_used_in_one_step_env_of_its_own_job() -> None:
    data = _load()
    for scope in (data.get("env", {}), *(job.get("env", {}) for job in data["jobs"].values())):
        assert not SECRETS.search(str(scope)), "a secret in a workflow- or job-wide env"
    seen: set[str] = set()
    for job_id, step in _steps():
        assert not SECRETS.search(step.get("run", "")), "a secret inside a script"
        assert not SECRETS.search(str(step.get("with", {}))), "a secret passed to an action"
        for name in SECRETS.findall(str(step.get("env", {}))):
            assert SECRET_HOME.get(name) == job_id, f"{name} used in {job_id}"
            seen.add(name)
    assert seen == set(SECRET_HOME)


def test_no_expression_inside_a_script() -> None:
    for _, step in _steps():
        assert "${{" not in step.get("run", ""), step.get("name")


def test_every_push_is_preceded_by_the_private_check() -> None:
    for _, step in _steps():
        script = step.get("run", "")
        lines = [line.strip() for line in script.splitlines()]
        check = next((i for i, line in enumerate(lines) if "require_private.sh" in line), None)
        for i, line in enumerate(lines):
            if any(push in line for push in PUSHES):
                assert check is not None, f"{step['name']}: pushes without the private check"
                assert check < i, f"{step['name']}: the private check comes after a push"


def test_signing_never_uses_the_public_log() -> None:
    for _, step in _steps():
        lines = step.get("run", "").replace("\\\n", " ").splitlines()
        for line in lines:
            if re.search(r"cosign (sign|attest|sign-blob) ", line):
                assert "--tlog-upload=false" in line, line
                assert "--key env://COSIGN_PRIVATE_KEY" in line, line


def test_images_go_to_the_private_release_packages_only() -> None:
    data = _load()
    assert data["env"]["REGISTRY"] == "ghcr.io/extravis-islamabad"
    text = _code()
    assert set(re.findall(r"\$REGISTRY/([\w-]+)", text)) == {
        "supportx-onprem-backend",
        "supportx-onprem-worker",
        "supportx-onprem-web",
        "supportx-onprem-bundle",
        "supportx-onprem-",  # supportx-onprem-$image, one of the three above
    }
    for line in text.splitlines():
        if "docker buildx build" in line:
            assert "${common[@]}" in line
    assert "--provenance=false" in text
    assert "--no-cache" in text


DIGEST_PINNED = re.compile(r"^[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}$")


def test_every_container_run_is_pinned_by_digest_or_our_own_build() -> None:
    data = _load()
    assert DIGEST_PINNED.fullmatch(data["env"]["TRIVY_IMAGE"])
    runs = 0
    for _, step in _steps():
        script = step.get("run", "").replace("\\\n", " ")
        for line in script.splitlines():
            if "docker run" not in line:
                continue
            runs += 1
            # Our own: the image built and checked in this job, by its unsigned tag.
            own = '"$ref"' in line and "$REGISTRY/supportx-onprem-$image:unsigned-" in script
            assert '"$TRIVY_IMAGE"' in line or own, line
    assert runs >= 3


def _stage() -> str:
    """The offline bundles' staging script."""
    return str(
        next(
            step["run"]
            for _, step in _steps()
            if step.get("name", "").startswith("Stage the offline bundles")
        )
    )


def test_every_offline_input_is_checked_against_its_lock_before_it_is_staged() -> None:
    """WP-014c S3: prerequisite charts and k3s files are refused unless they match the lock."""
    script = _stage()
    pulls, check_prereqs = script.index("helm pull"), script.index("check-prereqs")
    k3s_download, verify_k3s = (
        script.index('curl -fsSL --retry 3 -o "$RUNNER_TEMP/k3s'),
        script.index("verify-k3s"),
    )
    # One staging script (stage_bundle.sh), called only after the checks, with the folders that
    # were checked: the prerequisite charts' and this architecture's k3s files.
    staged = script.index("deploy/release/stage_bundle.sh")
    assert pulls < check_prereqs < staged
    assert k3s_download < verify_k3s < staged
    call = script[staged : script.index("done", staged)]
    assert '"$prereqs"' in call
    assert '"$RUNNER_TEMP/k3s/$arch"' in call
    # No ClamAV signatures in the bundle: their terms don't clearly allow it (item 80).
    assert "clamav" not in script.lower()


def test_oras_is_installed_by_checksum() -> None:
    """A build tool, but pinned like everything downloaded (the coordinator, WP-014c S3)."""
    oras = next(
        s for _, s in _steps() if str(s.get("uses", "")).startswith("oras-project/setup-oras@")
    )
    assert re.fullmatch(
        r"https://github\.com/oras-project/oras/releases/download/v[\d.]+/\S+", oras["with"]["url"]
    )
    assert re.fullmatch(r"[0-9a-f]{64}", oras["with"]["checksum"])


def test_the_sign_job_runs_on_amd64_as_its_oras_download_assumes() -> None:
    """Lane C's #869 review: setup-oras fetches the linux_amd64 build; the job must match."""
    sign = _load()["jobs"]["sign"]
    assert sign["runs-on"] == "ubuntu-24.04"  # GitHub's standard runner: amd64
    oras = next(s for s in sign["steps"] if str(s.get("uses", "")).startswith("oras-project/"))
    assert "linux_amd64" in oras["with"]["url"]
