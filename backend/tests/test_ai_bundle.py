"""`make ai-bundle` (AI-005, D-197): the offline bundle carries exactly the chart's pins, verified.

No network: the mirror is an httpx MockTransport, and the chart render is a captured excerpt in
the shape `templates/ai-models.yaml` renders (the parser is also run against the real chart by
`make chart-lint`'s ai-bundle profile, through the init containers it checks).
"""

import hashlib
import json
from pathlib import Path

import httpx
import pytest

from tooling import ai_bundle

CHAT = b"chat weights"
EMBED = b"embedding weights"
REV_CHAT = "a" * 40
REV_EMBED = "b" * 40


def _deployment(component: str, alias: str, repo: str, revision: str, pins: str) -> str:
    return f"""---
# Source: supportx/templates/ai-models.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: supportx-{component}
spec:
  template:
    spec:
      initContainers:
        - name: weights
          args:
            - |
              fetch() {{
                  if [ "${{SOURCE}}" = bundle ]; then
                    src="/bundle/ai/{repo}/resolve/{revision}/$path"
                  fi
              }}
{pins}
      containers:
        - name: server
          args:
            - --model
            - /models/x
            - --alias
            - {alias}
"""


def _render(chat_sha: str | None = None) -> str:
    chat = chat_sha or hashlib.sha256(CHAT).hexdigest()
    embed = hashlib.sha256(EMBED).hexdigest()
    return (
        _deployment(
            "llm-cpu",
            "qwen3-4b",
            "Qwen/Qwen3-4B-GGUF",
            REV_CHAT,
            f'              fetch "Qwen3-4B-Q4_K_M.gguf" "{chat}"',
        )
        + _deployment(
            "llm-embed",
            "bge-m3",
            "gpustack/bge-m3-GGUF",
            REV_EMBED,
            f'              fetch "bge-m3-Q8_0.gguf" "{embed}"',
        )
        + "---\nkind: Service\nmetadata:\n  name: supportx-llm-cpu\n"
    )


def _mirror(seen: list[str]) -> httpx.Client:
    bodies = {
        f"/Qwen/Qwen3-4B-GGUF/resolve/{REV_CHAT}/Qwen3-4B-Q4_K_M.gguf": CHAT,
        f"/gpustack/bge-m3-GGUF/resolve/{REV_EMBED}/bge-m3-Q8_0.gguf": EMBED,
    }

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        body = bodies.get(request.url.path)
        return httpx.Response(200, content=body) if body is not None else httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(answer))


def test_the_pins_come_from_the_rendered_chart() -> None:
    models = ai_bundle.pinned_models(_render())
    assert [(m.name, m.role, m.repo, m.revision) for m in models] == [
        ("qwen3-4b", "chat", "Qwen/Qwen3-4B-GGUF", REV_CHAT),
        ("bge-m3", "embeddings", "gpustack/bge-m3-GGUF", REV_EMBED),
    ]
    assert [f.path for f in models[0].files] == ["Qwen3-4B-Q4_K_M.gguf"]


def test_req_ai_005_the_bundle_is_laid_out_as_the_mirror_with_an_exact_manifest(
    tmp_path: Path,
) -> None:
    seen: list[str] = []
    with _mirror(seen) as client:
        manifest = ai_bundle.build(
            client, "https://mirror.example/", ai_bundle.pinned_models(_render()), tmp_path
        )
    chat = tmp_path / "ai/Qwen/Qwen3-4B-GGUF/resolve" / REV_CHAT / "Qwen3-4B-Q4_K_M.gguf"
    assert chat.read_bytes() == CHAT
    assert (
        seen[0]
        == f"https://mirror.example/Qwen/Qwen3-4B-GGUF/resolve/{REV_CHAT}/Qwen3-4B-Q4_K_M.gguf"
    )
    written = json.loads(manifest.read_text())
    assert manifest == tmp_path / "ai/manifest.json"
    assert written["format"] == 1
    assert written["models"][0]["files"] == [
        {
            "path": "Qwen3-4B-Q4_K_M.gguf",
            "sha256": hashlib.sha256(CHAT).hexdigest(),
            "size": len(CHAT),  # exact: the installer's free-space check uses it
        }
    ]
    assert not list(tmp_path.rglob("*.part"))


def test_a_file_not_matching_its_pin_refuses_the_bundle(tmp_path: Path) -> None:
    with _mirror([]) as client, pytest.raises(ai_bundle.BundleError, match="sha256"):
        ai_bundle.build(
            client, "https://mirror.example", ai_bundle.pinned_models(_render("0" * 64)), tmp_path
        )
    assert not (tmp_path / "ai/manifest.json").exists()
    assert not list(tmp_path.rglob("*.gguf*"))  # the bad copy is not kept


def test_a_missing_file_or_no_model_server_refuses(tmp_path: Path) -> None:
    gone = _render().replace("bge-m3-Q8_0.gguf", "renamed.gguf")
    with _mirror([]) as client, pytest.raises(ai_bundle.BundleError, match="HTTP 404"):
        ai_bundle.build(client, "https://mirror.example", ai_bundle.pinned_models(gone), tmp_path)
    with pytest.raises(ai_bundle.BundleError, match="no model server"):
        ai_bundle.pinned_models("---\nkind: Service\n")


def test_a_path_leaving_the_bundle_is_refused(tmp_path: Path) -> None:
    escaping = _render().replace('fetch "Qwen3-4B-Q4_K_M.gguf"', 'fetch "../../etc/x"')
    with _mirror([]) as client, pytest.raises(ai_bundle.BundleError, match="unsafe path"):
        ai_bundle.build(
            client, "https://mirror.example", ai_bundle.pinned_models(escaping), tmp_path
        )
